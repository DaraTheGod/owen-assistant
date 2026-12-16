"""System-tray icon: mute mic, show status, quit."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from owen.core.state import State

STATE_LABEL = {
    State.IDLE: "Idle - say \"Hey Owen\"",
    State.LISTENING: "Listening...",
    State.THINKING: "Thinking...",
    State.SPEAKING: "Speaking...",
    State.CONFIRMING: "Waiting for your yes/no",
    State.ERROR: "Something went wrong (see data/owen.log)",
}


def make_icon(colour: QColor, muted: bool = False) -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(colour, 6))
    p.setBrush(QBrush(QColor(15, 20, 35)))
    p.drawEllipse(6, 6, 52, 52)
    p.setBrush(QBrush(colour))
    p.setPen(Qt.NoPen)
    p.drawEllipse(22, 22, 20, 20)
    if muted:
        p.setPen(QPen(QColor(255, 60, 60), 7))
        p.drawLine(12, 52, 52, 12)
    p.end()
    return QIcon(pm)


class Tray(QSystemTrayIcon):
    def __init__(self, on_mute: Callable[[bool], None], on_quit: Callable[[], None],
                 on_settings: Callable[[], None] | None = None) -> None:
        super().__init__()
        self._on_mute = on_mute
        self.muted = False
        self.state = State.IDLE
        menu = QMenu()
        self.status_action = QAction(STATE_LABEL[State.IDLE], menu)
        self.status_action.setEnabled(False)
        menu.addAction(self.status_action)
        menu.addSeparator()
        if on_settings:
            cc = QAction("Open Control Center", menu)
            cc.triggered.connect(on_settings)
            menu.addAction(cc)
            self.activated.connect(
                lambda reason: reason == QSystemTrayIcon.ActivationReason.DoubleClick and on_settings())
        self.mute_action = QAction("Mute microphone", menu, checkable=True)
        self.mute_action.toggled.connect(self._toggle_mute)
        menu.addAction(self.mute_action)
        menu.addSeparator()
        quit_action = QAction("Quit Owen", menu)
        quit_action.triggered.connect(on_quit)
        menu.addAction(quit_action)
        self._menu = menu          # keep a reference
        self.setContextMenu(menu)
        self._refresh()

    def _toggle_mute(self, checked: bool) -> None:
        self.muted = checked
        self._on_mute(checked)
        self._refresh()

    def set_state(self, value: str) -> None:
        self.state = State(value)
        self._refresh()

    def _refresh(self) -> None:
        colour = QColor(0, 200, 255) if self.state != State.ERROR else QColor(255, 60, 60)
        if self.state == State.CONFIRMING:
            colour = QColor(255, 176, 0)
        self.setIcon(make_icon(colour, self.muted))
        label = "Microphone muted" if self.muted else STATE_LABEL.get(self.state, "")
        self.status_action.setText(label)
        self.setToolTip(f"Owen - {label}")

    def show_message(self, text: str) -> None:
        self.showMessage("Owen", text, QSystemTrayIcon.Information, 4000)
