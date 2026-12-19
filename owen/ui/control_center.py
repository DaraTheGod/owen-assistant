"""Control Center: settings + dashboard window (§13b).

Reads/writes config.yaml (comment-preserving) and .env (secrets shown only as
"set"/"not set", entered masked). Changes are applied live where possible.
Later phases add their own sections via `add_section`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget, QHeaderView, QComboBox,
)

from owen import __version__
from owen.core import startup
from owen.core.config import DATA, ROOT, settings_file
from owen.core.settings_io import env_is_set, save_local_values, save_yaml_values, set_env_value

if TYPE_CHECKING:
    from owen.core.app import Owen

log = logging.getLogger(__name__)
CONFIG = settings_file()       # config.local.yaml in a git checkout, so config.yaml stays public
REPO = "https://github.com/DaraTheGod/owen-assistant"
ENV = ROOT / ".env"

STYLE = """
QWidget { background: #14161b; color: #e6e8ee; font-size: 10pt; }
QListWidget { background: #0f1115; border: none; padding-top: 12px; }
QListWidget::item { padding: 10px 18px; border-radius: 6px; margin: 2px 8px; }
QListWidget::item:selected { background: #2a3550; color: #fff; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTableWidget {
  background: #1c1f26; border: 1px solid #2c313c; border-radius: 6px; padding: 4px 6px; }
QPushButton { background: #2a3550; border: none; border-radius: 6px; padding: 6px 14px; }
QPushButton:hover { background: #34456a; }
QPushButton#danger { background: #5a2a2a; }
QHeaderView::section { background: #1c1f26; border: none; padding: 4px; }
QLabel#h1 { font-size: 15pt; font-weight: 600; }
QLabel#h2 { font-size: 11pt; font-weight: 600; margin-top: 10px; }
QLabel#muted { color: #8a91a0; }
"""


@dataclass
class Field:
    path: tuple[str, ...]
    label: str
    kind: str = "text"          # text | bool | int | float | choice
    hint: str = ""
    choices: tuple[str, ...] = ()
    lo: float = 0
    hi: float = 100000
    step: float = 0.1
    default: Any = None         # what Owen uses when config.yaml doesn't have it (an older installed config)


GENERAL = [
    Field(("assistant", "user_title"), "How Owen addresses you", hint='e.g. "boss"; empty = none'),
    Field(("assistant", "greet_on_start"), "Greet on start", "bool"),
    Field(("assistant", "profile"), "File about you (restart)", hint="empty = PROFILE.md next to Owen or in Documents"),
    Field(("skills", "weather_city"), "Weather city", hint="empty = guess from IP"),
    Field(("skills", "units"), "Units", "choice", choices=("metric", "imperial")),
    Field(("skills", "router_fast_path"), "Fast path (no AI for simple commands)", "bool"),
    Field(("ui", "overlay"), "Screen-edge glow (restart)", "bool"),
    Field(("ui", "fps"), "Glow frame rate (restart)", "int", lo=15, hi=120),
    Field(("ui", "captions_you"), "Captions of your words", "bool", hint="shown at the bottom while you talk",
          default=True),
    Field(("ui", "captions_owen"), "Captions of Owen's speech", "bool", hint="the sentence he is saying",
          default=True),
]
VOICE = [
    Field(("voice", "ptt_hotkey"), "Push-to-talk hotkey", hint="e.g. ctrl+alt+o"),
    Field(("voice", "wake_model"), "Wake word model", hint="models/hey_owen.onnx"),
    Field(("voice", "wake_threshold"), "Wake sensitivity threshold", "float", lo=0.05, hi=0.99, step=0.05),
    Field(("voice", "silence_seconds"), "Stop after silence (s)", "float", lo=0.3, hi=5),
    Field(("voice", "follow_up_seconds"), "Follow-up window (s)", "float", lo=0, hi=30, step=1),
    Field(("voice", "tts_voice"), "Voice", hint="edge-tts voice name"),
    Field(("voice", "tts_rate"), "Speaking rate", hint='e.g. "+5%"'),
    Field(("voice", "live_ears"), "Live hearing (AssemblyAI; words while you talk)", "bool",
          hint="needs the AssemblyAI key on the AI models page", default=True),
    Field(("voice", "cloud_ears"), "Cloud ears (backup when live hearing fails)", "bool", default=True),
    Field(("voice", "stt_model"), "Speech model (restart)", "choice",
          choices=("tiny.en", "base.en", "small.en", "medium.en")),
]
ALERTS = [
    Field(("proactive", "enabled"), "Speak up on my own (alerts)", "bool"),
    Field(("proactive", "battery_low"), "Low battery warning", "bool"),
    Field(("proactive", "low_percent"), "Low battery at (%)", "int", lo=5, hi=50),
    Field(("proactive", "battery_full"), "Tell me when full and still plugged in", "bool"),
    Field(("proactive", "downloads"), "Download finished", "bool"),
    Field(("proactive", "calendar"), "Calendar event soon", "bool"),
    Field(("proactive", "calendar_minutes"), "Minutes before an event", "int", lo=1, hi=120),
    Field(("proactive", "vip_messages"), "VIP messages (Telegram/Gmail)", "bool",
          hint="names go in config.yaml under proactive: vip"),
    Field(("proactive", "morning_briefing"), "Morning briefing", "bool"),
]
MODELS = [
    Field(("llm", "routes", "fast"), "Fast model"),
    Field(("llm", "routes", "smart"), "Smart model"),
    Field(("llm", "routes", "vision"), "Vision model"),
    Field(("llm", "routes", "control"), "Screen control model", hint="must support images and tools"),
    Field(("llm", "monthly_budget_usd"), "Monthly budget (USD)", "float", lo=0, hi=1000, step=1),
    Field(("agent", "max_tool_steps"), "Max tool steps per request", "int", lo=1, hi=50),
    Field(("agent", "history_turns"), "Short-term memory (messages)", "int", lo=0, hi=200),
]
SECRETS = [("OPENROUTER_API_KEY", "OpenRouter API key"),
           ("ASSEMBLYAI_API_KEY", "AssemblyAI key (live hearing)")]


def _get(cfg: dict, path: tuple[str, ...]) -> Any:
    for k in path:
        cfg = cfg.get(k, {}) if isinstance(cfg, dict) else {}
    return None if cfg == {} else cfg


def _put(cfg: dict, path: tuple[str, ...], value: Any) -> None:
    for k in path[:-1]:
        cfg = cfg.setdefault(k, {})
    cfg[path[-1]] = value


def _usage_rows(limit: int = 200) -> list[dict]:
    f = DATA / "usage.jsonl"
    if not f.exists():
        return []
    rows: deque[dict] = deque(maxlen=limit)
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return list(rows)


def _tail(path, n: int = 200) -> str:
    if not path.exists():
        return "(nothing yet)"
    with path.open(encoding="utf-8", errors="replace") as fh:
        return "".join(deque(fh, maxlen=n)) or "(nothing yet)"


class FormPage(QWidget):
    """A form bound to config.yaml fields, with Save."""

    def __init__(self, title: str, fields: list[Field], owen: "Owen", on_saved: Callable[[set], None]) -> None:
        super().__init__()
        self.fields, self.owen, self.on_saved = fields, owen, on_saved
        self.widgets: dict[tuple[str, ...], QWidget] = {}
        lay = QVBoxLayout(self)
        h = QLabel(title, objectName="h1")
        lay.addWidget(h)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        for f in fields:
            w = self._make(f, self._current(f))
            if f.hint:
                w.setToolTip(f.hint)
                if isinstance(w, QLineEdit):
                    w.setPlaceholderText(f.hint)
            self.widgets[f.path] = w
            form.addRow(f.label, w)
        lay.addLayout(form)
        self.extra = QVBoxLayout()
        lay.addLayout(self.extra)
        row = QHBoxLayout()
        row.addStretch()
        save = QPushButton("Save")
        save.clicked.connect(self.save)
        row.addWidget(save)
        lay.addLayout(row)
        lay.addStretch()

    @staticmethod
    def _make(f: Field, v: Any) -> QWidget:
        if f.kind == "bool":
            w = QCheckBox()
            w.setChecked(bool(v))
        elif f.kind == "int":
            w = QSpinBox()
            w.setRange(int(f.lo), int(f.hi))
            w.setValue(int(v or 0))
        elif f.kind == "float":
            w = QDoubleSpinBox()
            w.setRange(f.lo, f.hi)
            w.setSingleStep(f.step)
            w.setDecimals(2)
            w.setValue(float(v or 0))
        elif f.kind == "choice":
            w = QComboBox()
            w.addItems(list(f.choices))
            if v is not None and str(v) not in f.choices:
                w.addItem(str(v))
            w.setCurrentText(str(v or ""))
        else:
            w = QLineEdit("" if v is None else str(v))
        return w

    def _value(self, f: Field) -> Any:
        w = self.widgets[f.path]
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, (QSpinBox, QDoubleSpinBox)):
            return w.value()
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text().strip()

    def _current(self, f: Field) -> Any:
        v = _get(self.owen.cfg, f.path)
        return f.default if v is None else v

    def save(self) -> None:
        def changed(f: Field) -> bool:
            new, now = self._value(f), self._current(f)
            return new != now and not (new in ("", None) and now in ("", None))   # an empty box is not a change
        changes = {f.path: self._value(f) for f in self.fields if changed(f)}
        if not changes:
            return
        try:
            (save_local_values if CONFIG.name == "config.local.yaml" else save_yaml_values)(CONFIG, changes)
        except (KeyError, ValueError, OSError) as e:
            QMessageBox.warning(self, "Owen", f"Couldn't save: {e}")
            return
        for path, value in changes.items():
            _put(self.owen.cfg, path, value)
        self.on_saved({p[0] + "." + p[1] for p in changes})


class ControlCenter(QWidget):
    def __init__(self, owen: "Owen") -> None:
        super().__init__()
        self.owen = owen
        self.setWindowTitle("Owen — Control Center")
        self.resize(900, 620)
        self.setStyleSheet(STYLE)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.nav = QListWidget()
        self.nav.setFixedWidth(190)
        self.stack = QStackedWidget()
        self.stack.setContentsMargins(18, 18, 18, 18)
        root.addWidget(self.nav)
        root.addWidget(self.stack, 1)
        self.nav.currentRowChanged.connect(self._show)
        self._refreshers: list[Callable[[], None]] = []

        self.add_section("Dashboard", self._dashboard())
        self.add_section("General", FormPage("General", GENERAL, owen, self._applied))
        self.add_section("Voice", FormPage("Voice", VOICE, owen, self._applied))
        self.add_section("Alerts", FormPage("Alerts", ALERTS, owen, self._applied))
        models = FormPage("AI models", MODELS, owen, self._applied)
        self._secrets(models.extra)
        self.add_section("AI models", models)
        self.add_section("Skills & safety", self._skills())
        self.add_section("Activity", self._activity())
        self.add_section("Memory", self._memory())
        self.add_section("Routines", self._routines())
        self.add_section("About", self._about())
        self.nav.setCurrentRow(0)

    # ---- plumbing -------------------------------------------------------
    def add_section(self, name: str, page: QWidget, refresh: Callable[[], None] | None = None) -> None:
        self.nav.addItem(name)
        self.stack.addWidget(page)
        if refresh:
            self._refreshers.append(refresh)

    def _show(self, row: int) -> None:
        self.stack.setCurrentIndex(row)
        for r in self._refreshers:
            r()

    def open(self) -> None:
        for r in self._refreshers:
            r()
        self.show()
        self.raise_()
        self.activateWindow()

    def _applied(self, sections: set) -> None:
        """Apply saved settings live."""
        if "voice.ptt_hotkey" in sections:
            ok = self.owen.start_hotkey()
            if not ok:
                QMessageBox.warning(self, "Owen", "That hotkey couldn't be registered (in use or invalid).")
        if {"voice.wake_model", "voice.wake_threshold"} & sections:
            threading.Thread(target=self.owen.load_wake, daemon=True).start()
        self.owen.bus.notify("Settings saved")

    # ---- pages ----------------------------------------------------------
    def _dashboard(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Dashboard", objectName="h1"))
        self.dash = QLabel(objectName="muted")
        self.dash.setTextFormat(Qt.RichText)
        lay.addWidget(self.dash)
        self.autostart = QCheckBox("Start Owen when I log in to Windows")
        self.autostart.setChecked((startup.startup_folder() / startup.SHORTCUT_NAME).exists())
        self.autostart.toggled.connect(self._toggle_autostart)
        lay.addWidget(self.autostart)
        lay.addStretch()

        def refresh() -> None:
            from owen.llm.usage import spending
            day, month = spending(_usage_rows(100_000))
            budget = float(self.owen.cfg["llm"].get("monthly_budget_usd", 0) or 0)
            hotkey = self.owen.vcfg.get("ptt_hotkey", "")
            wake = "loaded" if getattr(self.owen, "wake", None) else "not loaded (push-to-talk only)"
            self.dash.setText(
                f"<p style='font-size:12pt;color:#e6e8ee'>Spent this month: <b>${month.cost:.3f}</b>"
                f" of ${budget:.2f}</p>"
                f"<p>Today: {day.line()}</p>"
                f"<p>This month: {month.line()}</p>"
                f"<p>Push-to-talk: <b>{hotkey}</b> &nbsp;·&nbsp; Wake word: {wake}</p>"
                f"<p>Skills loaded: {len(self.owen.tools.tools)}</p>")
        self._refreshers.append(refresh)
        return w

    def _toggle_autostart(self, on: bool) -> None:
        try:
            startup.install_startup() if on else startup.remove_startup()
        except OSError as e:
            QMessageBox.warning(self, "Owen", f"Couldn't change startup: {e}")

    def _secrets(self, lay: QVBoxLayout) -> None:
        lay.addWidget(QLabel("Keys (stored only in .env; never shown)", objectName="muted"))
        for name, label in SECRETS:
            row = QHBoxLayout()
            status = QLabel()
            entry = QLineEdit()
            entry.setEchoMode(QLineEdit.Password)
            entry.setPlaceholderText("paste a new value to replace")
            btn = QPushButton("Set")

            def upd(status=status, name=name) -> None:
                status.setText(f"{label}: " + ("set ✓" if env_is_set(ENV, name) else "not set"))

            def apply(_=False, entry=entry, name=name, upd=upd) -> None:
                v = entry.text().strip()
                entry.clear()
                if v:
                    set_env_value(ENV, name, v)
                    self._apply_secret(name, v)
                    upd()
                    for r in self._refreshers:      # e.g. the live-hearing balance of the new key
                        r()
            btn.clicked.connect(apply)
            upd()
            row.addWidget(status, 1)
            row.addWidget(entry, 2)
            row.addWidget(btn)
            lay.addLayout(row)
        self._live_balance(lay)

    def _live_balance(self, lay: QVBoxLayout) -> None:
        """AssemblyAI shows the real balance only on its dashboard: Owen's own count per key, plus a link."""
        import os

        from owen.voice.live_usage import DASHBOARD, LiveUsage, describe
        row = QHBoxLayout()
        info = QLabel(wordWrap=True, objectName="muted")
        dash = QPushButton("Open AssemblyAI dashboard")
        dash.clicked.connect(lambda: __import__("webbrowser").open(DASHBOARD))
        row.addWidget(info, 1)
        row.addWidget(dash)
        lay.addLayout(row)

        def refresh() -> None:
            key = os.environ.get("ASSEMBLYAI_API_KEY", "").strip()
            if not key:
                info.setText("Live hearing: no AssemblyAI key yet. Make a free account (no card), copy its API key, "
                             "paste it above.")
                return
            info.setText("Live hearing — " + describe(LiveUsage(DATA / "live_usage.json").report(key)))
        refresh()
        self._refreshers.append(refresh)

    def _apply_secret(self, name: str, value: str) -> None:
        """Update the in-memory provider key (config.yaml references it as ${NAME})."""
        provider = {"OPENROUTER_API_KEY": "openrouter"}.get(name)
        p = self.owen.cfg["llm"].get("providers", {}).get(provider)
        if isinstance(p, dict):
            p["api_key"] = value
            self.owen.llm._clients.clear()   # rebuilt with the new key on next call

    def _skills(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Skills & safety", objectName="h1"))
        lay.addWidget(QLabel("🟢 auto · 🟡 says what it's doing · 🔴 asks for a spoken “yes”", objectName="muted"))
        table = QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(["Skill", "Safety", "What it does"])
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        icon = {"auto": "🟢 auto", "notify": "🟡 notify", "confirm": "🔴 confirm"}
        tools = sorted(self.owen.tools.tools.values(), key=lambda t: t.name)
        table.setRowCount(len(tools))
        for i, t in enumerate(tools):
            for j, text in enumerate((t.name, icon.get(t.safety.value, t.safety.value), t.description)):
                table.setItem(i, j, QTableWidgetItem(text))
        table.resizeColumnsToContents()
        lay.addWidget(table)
        return w

    def _activity(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Activity", objectName="h1"))
        lay.addWidget(QLabel("Every 🟡/🔴 action (data/actions.log) and recent AI calls", objectName="muted"))
        actions = QPlainTextEdit(readOnly=True)
        usage = QPlainTextEdit(readOnly=True)
        lay.addWidget(actions, 2)
        lay.addWidget(usage, 1)

        def refresh() -> None:
            actions.setPlainText(_tail(DATA / "actions.log"))
            actions.verticalScrollBar().setValue(actions.verticalScrollBar().maximum())
            lines = [f"{r.get('ts', '')[:19]}  {r.get('route', ''):6} {r.get('model', ''):28} "
                     f"${r.get('cost_usd', 0):.4f}  {r.get('seconds', 0):.1f}s" for r in _usage_rows(50)]
            usage.setPlainText("\n".join(lines) or "(no AI calls yet)")
        self._refreshers.append(refresh)
        return w

    def _memory(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Memory", objectName="h1"))
        lay.addWidget(QLabel("Recent conversation Owen remembers (stored locally)", objectName="muted"))
        view = QPlainTextEdit(readOnly=True)
        lay.addWidget(view)
        clear = QPushButton("Forget conversation history", objectName="danger")
        lay.addWidget(clear, 0, Qt.AlignRight)

        def refresh() -> None:
            turns = self.owen.memory.recent_turns(limit=40)
            view.setPlainText("\n\n".join(f"{t['role']}: {t['content']}" for t in turns) or "(empty)")

        def do_clear() -> None:
            if QMessageBox.question(self, "Owen", "Forget all conversation history?") == QMessageBox.Yes:
                self.owen.memory.clear()
                refresh()
        clear.clicked.connect(do_clear)
        self._refreshers.append(refresh)

        # what Owen learned from its own work: how apps and sites work, what failed, what worked
        from owen.memory import lessons
        lay.addWidget(QLabel("What Owen learned from its own work", objectName="h2"))
        lay.addWidget(QLabel("How apps and sites work, and ways that failed or worked. Owen reads these before similar "
                             "work.", objectName="muted"))
        learned = QListWidget()
        lay.addWidget(learned)
        forget = QPushButton("Forget this lesson", objectName="danger")
        lay.addWidget(forget, 0, Qt.AlignRight)

        def refresh_lessons() -> None:
            learned.clear()
            for x in sorted(lessons.STORE.all(), key=lambda x: (x.where, x.kind)):
                learned.addItem(x.line()[2:])
                learned.item(learned.count() - 1).setData(Qt.UserRole, (x.where, x.text))
            if not learned.count():
                learned.addItem("(nothing yet)")

        def do_forget() -> None:
            it = learned.currentItem()
            key = it.data(Qt.UserRole) if it else None
            if key and lessons.STORE.forget(key[0], key[1]):
                refresh_lessons()
        forget.clicked.connect(do_forget)
        self._refreshers.append(refresh_lessons)
        return w

    def _routines(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Routines & learned skills", objectName="h1"))
        lay.addWidget(QLabel("Say 'when I say good night, ...' or 'learn how to ...' to add one.",
                             objectName="muted"))
        items = QListWidget()
        lay.addWidget(items)
        row = QHBoxLayout()
        run_b, ren_b, del_b = QPushButton("Run now"), QPushButton("Rename"), QPushButton("Delete", objectName="danger")
        for b in (run_b, ren_b, del_b):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        status = QLabel("", objectName="muted")
        lay.addWidget(status)

        def store():
            return getattr(self.owen, "routines", None)

        def refresh() -> None:
            items.clear()
            s = store()
            for r in (s.list() if s else []):
                kind = "skill" if r["kind"] == "learned" else "routine"
                need = f" — needs {', '.join(r['params'])}" if r["params"] else ""
                items.addItem(f"{r['name']}  [{kind}, {len(r['steps'])} steps]{need}")
                items.item(items.count() - 1).setData(Qt.UserRole, r["name"])

        def selected() -> str | None:
            it = items.currentItem()
            return it.data(Qt.UserRole) if it else None

        def do_run() -> None:
            name, loop = selected(), getattr(self.owen, "loop", None)
            if not name or not loop or not loop.is_running():
                return
            status.setText(f"Running '{name}'...")
            fut = asyncio.run_coroutine_threadsafe(
                self.owen.agent.run_tool("run_routine", {"name": name}), loop)
            fut.add_done_callback(lambda f: log.info("routine %s: %s", name,
                                                     f.exception() or f.result()))

        def do_rename() -> None:
            name, s = selected(), store()
            if not name or not s:
                return
            new, ok = QInputDialog.getText(self, "Owen", f"New name for '{name}':", text=name)
            if ok and new.strip() and s.rename(name, new.strip()):
                refresh()

        def do_delete() -> None:
            name, s = selected(), store()
            if name and s and QMessageBox.question(self, "Owen", f"Delete '{name}'?") == QMessageBox.Yes:
                s.delete(name)
                refresh()

        run_b.clicked.connect(do_run)
        ren_b.clicked.connect(do_rename)
        del_b.clicked.connect(do_delete)
        self._refreshers.append(refresh)
        return w

    def _about(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"Owen {__version__}", objectName="h1"))
        txt = QLabel("A calm, capable desktop voice assistant. Open source (MIT): "
                     f'<a href="{REPO}">{REPO.removeprefix("https://")}</a><br>'
                     f"Config: {CONFIG}<br>Data: {DATA}<br><br>"
                     "Say “open your settings” or double-click the tray icon to open this window.",
                     objectName="muted")
        txt.setWordWrap(True)
        txt.setOpenExternalLinks(True)
        lay.addWidget(txt)
        lay.addStretch()
        return w
