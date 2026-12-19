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

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QTableWidget,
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
GUIDE = REPO + "/blob/main/docs/models.md"
MODELS_INTRO = (
    "Owen gives each job its own model. A name like <b>meta/muse-ember-1.1</b> runs on OpenRouter: one key for "
    "every model. To use your own DeepSeek, Anthropic, OpenAI, Groq, Gemini or Mistral key, or free models on this "
    "PC (Ollama), add the provider under <b>Your own providers</b> below and pick its model there. You can also type "
    "<b>provider:model</b> here, e.g. deepseek:deepseek-chat. "
    f'<a href="{GUIDE}" style="color:#7aa7ff">Full guide</a>')
ABOUT_YOU_INTRO = (
    "Tell Owen about yourself, in your own words: your name, where you live, your work or school, your projects, "
    "and how you like answers. Owen keeps a short summary in mind and uses the parts that fit what you ask. "
    "It stays in a file on this PC; parts of it go to the AI model with your requests, as background. "
    "Never write passwords or card numbers here.")
ABOUT_YOU_TEMPLATE = """# About me
Name:
I live in:
I work / study:
My projects:
What I enjoy:

# How I like Owen to talk to me
- 

# Rules for Owen
- 
"""
_MODEL_HINT = "an OpenRouter name, or provider:model"
MODELS = [
    Field(("llm", "routes", "fast"), "Fast model (chat, simple tasks)", hint=_MODEL_HINT),
    Field(("llm", "routes", "smart"), "Smart model (hard questions)", hint=_MODEL_HINT),
    Field(("llm", "routes", "vision"), "Vision model (sees the screen)", hint="must see images; " + _MODEL_HINT),
    Field(("llm", "routes", "control"), "Screen control model", hint="must see images and use tools"),
    Field(("llm", "monthly_budget_usd"), "Monthly budget (USD)", "float", lo=0, hi=1000, step=1),
    Field(("agent", "max_tool_steps"), "Max tool steps per request", "int", lo=1, hi=50),
    Field(("agent", "history_turns"), "Short-term memory (messages)", "int", lo=0, hi=200),
]
SECRETS = [("OPENROUTER_API_KEY", "OpenRouter API key"),
           ("ASSEMBLYAI_API_KEY", "AssemblyAI key (live hearing)")]


class _Done(QObject):
    """Brings a result from a worker thread back to the window's thread."""
    done = Signal(object)


def _scrolling(page: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setWidget(page)
    return area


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

    def __init__(self, title: str, fields: list[Field], owen: "Owen", on_saved: Callable[[set], None],
                 intro: str = "", check: Callable[[dict], str | None] | None = None) -> None:
        super().__init__()
        self.fields, self.owen, self.on_saved, self.check = fields, owen, on_saved, check
        self.widgets: dict[tuple[str, ...], QWidget] = {}
        lay = QVBoxLayout(self)
        h = QLabel(title, objectName="h1")
        lay.addWidget(h)
        if intro:
            note = QLabel(intro, objectName="muted", wordWrap=True, openExternalLinks=True)
            lay.addWidget(note)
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
        row = QHBoxLayout()
        row.addStretch()
        save = QPushButton("Save")
        save.clicked.connect(self.save)
        row.addWidget(save)
        lay.addLayout(row)                          # right under its boxes, before any extra parts of the page
        self.extra = QVBoxLayout()
        lay.addLayout(self.extra)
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
        problem = self.check(changes) if self.check else None
        if problem:
            QMessageBox.warning(self, "Owen", problem)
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
        self.add_section("About you", self._about_you())
        self.add_section("Voice", FormPage("Voice", VOICE, owen, self._applied))
        self.add_section("Alerts", FormPage("Alerts", ALERTS, owen, self._applied))
        models = FormPage("AI models", MODELS, owen, self._applied, intro=MODELS_INTRO, check=self._check_models)
        self._secrets(models.extra)
        self._providers(models.extra, models)
        self.add_section("AI models", _scrolling(models))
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
            wake = "model loaded" if getattr(self.owen, "wake", None) else "say “Owen, …” (no wake model)"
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

    def _about_you(self) -> QWidget:
        """The user's own profile (PROFILE.md), written here instead of by hand. Read again at the next request."""
        from pathlib import Path

        import re

        from owen.core.safety import has_key
        from owen.skills.memory_tools import LONG_DIGITS

        def secret_value(line: str) -> bool:           # a real secret, not a rule like "never type my passwords"
            return bool(LONG_DIGITS.search(line) or has_key(line) or
                        re.search(r"\b(pass(word|code)?|pin|otp|cvv)\s*[:=]\s*\S", line, re.I))
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("About you", objectName="h1"))
        lay.addWidget(QLabel(ABOUT_YOU_INTRO, objectName="muted", wordWrap=True))
        box = QPlainTextEdit()
        box.setPlaceholderText(ABOUT_YOU_TEMPLATE)
        lay.addWidget(box, 1)
        where, save = QLabel(objectName="muted", wordWrap=True), QPushButton("Save")
        row = QHBoxLayout()
        row.addWidget(where, 1)
        row.addWidget(save)
        lay.addLayout(row)

        def target() -> Path:
            profile = getattr(self.owen, "profile", None)
            return getattr(profile, "path", None) or DATA / "PROFILE.md"

        def load() -> None:
            p = target()
            text = p.read_text(encoding="utf-8-sig", errors="replace") if p.is_file() else ""
            box.setPlainText(text or ABOUT_YOU_TEMPLATE)
            where.setText(f"Kept in {p}")

        def do_save() -> None:
            text = box.toPlainText()
            if any(secret_value(line) for line in text.splitlines()):
                QMessageBox.warning(self, "Owen", "That looks like a password, key or card number. Owen never keeps "
                                                  "those: please remove it, then Save again.")
                return
            p = target()
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text.rstrip() + "\n", encoding="utf-8")
            except OSError as e:
                QMessageBox.warning(self, "Owen", f"Couldn't save: {e}")
                return
            profile = getattr(self.owen, "profile", None)
            if profile is not None:
                profile.path = p                       # read again (and summarized) at the next request
            where.setText(f"Saved ✓ in {p}")
            self.owen.bus.notify("Saved. Owen will use it from your next request.")

        save.clicked.connect(do_save)
        load()                                         # once: switching pages must not wipe what you are typing
        return w

    def _check_models(self, changes: dict) -> str | None:
        from owen.llm import providers as P
        specs = [v for path, v in changes.items() if path[:2] == ("llm", "routes")]
        missing = P.unknown(specs, self.owen.cfg["llm"].get("providers", {}))
        if missing:
            return (f"“{missing[0]}” isn't set up yet. Add it under “Your own providers” (below) first, "
                    "or use an OpenRouter model name (no prefix).")
        return None

    def _providers(self, lay: QVBoxLayout, page: FormPage) -> None:
        """Add your own provider: pick, paste the key, Test and save, then pick a model and its job."""
        import os
        import webbrowser

        from owen.llm import providers as P
        lay.addWidget(QLabel("Your own providers", objectName="h2"))
        lay.addWidget(QLabel(
            "Use your own key from another AI company, or free models on this PC (Ollama).<br>"
            "1. Pick the provider.<br>"
            "2. Paste its key. “Get a key” opens the page where you make one.<br>"
            "3. Press “Test and save”.<br>"
            "4. Pick a model and the job it does, then press “Use this model”.<br>"
            "Hearing your voice stays on OpenRouter or this PC; web search works best with OpenRouter.",
            objectName="muted", wordWrap=True))
        have = QLabel(objectName="muted", wordWrap=True)
        lay.addWidget(have)

        kind, name, url = QComboBox(), QLineEdit(), QLineEdit()
        for n, p in P.PRESETS.items():
            kind.addItem(p.label, n)
        kind.addItem("Other (any OpenAI-compatible service)", "")
        name.setPlaceholderText("short name, e.g. together")
        url.setPlaceholderText("https://.../v1")
        key = QLineEdit()
        key.setEchoMode(QLineEdit.Password)
        get_key = QPushButton("Get a key")
        key_row = QHBoxLayout()
        key_row.addWidget(key, 1)
        key_row.addWidget(get_key)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.addRow("Provider", kind)
        form.addRow("Short name", name)
        form.addRow("Address", url)
        form.addRow("API key", key_row)
        lay.addLayout(form)
        go = QPushButton("Test and save")
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(go)
        lay.addLayout(row)
        status = QLabel(wordWrap=True)
        lay.addWidget(status)

        models, job, use = QComboBox(), QComboBox(), QPushButton("Use this model")
        models.setEditable(True)
        models.setMinimumWidth(260)
        models.lineEdit().setPlaceholderText("Test first, or type a model name")
        jobs = {"Fast (chat, simple tasks)": "fast", "Smart (hard questions)": "smart",
                "Vision (sees the screen)": "vision", "Screen control": "control"}
        job.addItems(list(jobs))
        pick = QHBoxLayout()
        pick.addWidget(QLabel("Model"))
        pick.addWidget(models, 2)
        pick.addWidget(QLabel("for"))
        pick.addWidget(job, 1)
        pick.addWidget(use)
        lay.addLayout(pick)

        def providers() -> dict:
            return self.owen.cfg["llm"].setdefault("providers", {})

        def refresh_have() -> None:
            mine = [n for n in providers() if n != P.BUILT_IN]
            if not mine:
                have.setText("Set up now: none. Owen uses OpenRouter for everything.")
                return
            parts = []
            for n in mine:
                u = str(providers()[n].get("base_url", ""))
                parts.append(f"<b>{n}</b> " + ("(key saved ✓)" if env_is_set(ENV, P.env_name(n)) or
                                               os.environ.get(P.env_name(n)) else "(no key yet)"
                                               if P.needs_key(u) else "(this PC, no key)"))
            have.setText("Set up now: " + ", ".join(parts) + ". Use their models as name:model.")

        def chosen() -> None:
            n = kind.currentData()
            preset = P.PRESETS.get(n)
            name.setText(n or "")
            url.setText(preset.base_url if preset else "")
            name.setReadOnly(bool(preset))
            get_key.setEnabled(bool(preset and preset.keys_page))
            update_key()
            models.clear()
            if preset and preset.example:
                models.setEditText(preset.example)

        def update_key() -> None:
            n, u = name.text().strip(), url.text().strip()
            needed = P.needs_key(u) if u else True
            key.setEnabled(needed)
            saved = bool(n) and (env_is_set(ENV, P.env_name(n)) or bool(os.environ.get(P.env_name(n))))
            key.setPlaceholderText("no key needed" if not needed else
                                   "key saved ✓ (paste a new one to replace)" if saved else "paste the key")

        def open_keys() -> None:
            preset = P.PRESETS.get(kind.currentData())
            if preset and preset.keys_page:
                webbrowser.open(preset.keys_page)

        done = _Done(self)
        self._provider_signal = done                       # keep it alive

        def test_and_save() -> None:
            n, u, k = name.text().strip(), url.text().strip(), key.text().strip()
            problem = P.check(n, u)
            if problem:
                status.setText(problem)
                return
            k = k or os.environ.get(P.env_name(n), "")
            if P.needs_key(u) and not k:
                status.setText("Paste the key first. “Get a key” opens the page where you make one.")
                return
            status.setText(f"Testing {n}…")
            go.setEnabled(False)

            def work() -> None:
                try:
                    done.done.emit((n, u, k, P.list_models(u, k), ""))
                except P.ProviderError as e:
                    done.done.emit((n, u, k, [], str(e)))
            threading.Thread(target=work, daemon=True, name="owen-provider-test").start()

        def tested(result: tuple) -> None:
            n, u, k, found, error = result
            go.setEnabled(True)
            if error and QMessageBox.question(
                    self, "Owen", f"The test didn't work:\n\n{error}\n\nSave {n} anyway?") != QMessageBox.Yes:
                status.setText(error)
                return
            try:
                P.save(CONFIG, n, u)
                if k and P.needs_key(u):
                    set_env_value(ENV, P.env_name(n), k)
            except (KeyError, ValueError, OSError) as e:
                status.setText(f"Couldn't save: {e}")
                return
            key.clear()
            providers()[n] = {"base_url": u, **({"api_key": k} if P.needs_key(u) else {})}
            self.owen.llm._clients.pop(n, None)            # rebuilt with the new address and key
            log.info("provider %s saved (%d models listed)", n, len(found))
            if found:
                example = models.currentText().strip()
                models.clear()
                models.addItems(found[:500])
                models.setCurrentText(example if example in found else found[0])
                status.setText(f"{n} works ✓ and is saved: {len(found)} models. Pick one below and its job, "
                               "then press “Use this model”.")
            else:
                status.setText(f"{n} is saved. Type a model name below (from the provider's website).")
            refresh_have()
            update_key()

        def use_model() -> None:
            n, m = name.text().strip(), models.currentText().strip()
            if not m:
                status.setText("Pick or type a model name first.")
                return
            if n not in providers():
                status.setText("Press “Test and save” first, so Owen knows this provider.")
                return
            spec = m if m.startswith(n + ":") else f"{n}:{m}"
            path = ("llm", "routes", jobs[job.currentText()])
            box = page.widgets[path]
            if isinstance(box, QLineEdit):
                box.setText(spec)
                page.save()
                status.setText(f"{job.currentText().split(' (')[0]} model is now {spec} ✓. "
                               "To go back, type the old name in the box above and press Save.")

        kind.currentIndexChanged.connect(lambda _: chosen())
        name.textChanged.connect(lambda _: update_key())
        url.textChanged.connect(lambda _: update_key())
        get_key.clicked.connect(open_keys)
        go.clicked.connect(test_and_save)
        done.done.connect(tested)
        use.clicked.connect(use_model)
        chosen()
        refresh_have()
        self._refreshers.append(refresh_have)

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
                     f'<a href="{REPO}" style="color:#7aa7ff">{REPO.removeprefix("https://")}</a><br>'
                     f"Config: {CONFIG}<br>Data: {DATA}<br><br>"
                     "Say “open your settings” or double-click the tray icon to open this window.",
                     objectName="muted")
        txt.setWordWrap(True)
        txt.setOpenExternalLinks(True)
        lay.addWidget(txt)
        lay.addStretch()
        return w
