"""Siri-style edge glow: a transparent, click-through, always-on-top window over the whole screen."""
from __future__ import annotations

import ctypes
import math
import sys
import time
from typing import Callable

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QGuiApplication, QImage, QPainter,
                           QPainterPath, QPolygonF)
from PySide6.QtWidgets import QWidget

from owen.core.state import State, StateBus

# (colour A, colour B) per state; the glow sweeps between them around the edge.
COLOURS: dict[State, tuple[QColor, QColor]] = {
    State.LISTENING: (QColor(0, 200, 255), QColor(60, 110, 255)),
    State.THINKING: (QColor(170, 80, 255), QColor(255, 80, 200)),
    State.SPEAKING: (QColor(0, 230, 200), QColor(80, 160, 255)),
    State.CONFIRMING: (QColor(255, 176, 0), QColor(255, 120, 0)),
    State.ERROR: (QColor(255, 40, 40), QColor(200, 0, 60)),
}


class Bridge(QObject):
    """Moves StateBus callbacks (any thread) onto the Qt GUI thread."""
    state_changed = Signal(str)
    level_changed = Signal(float)
    notified = Signal(str)
    words_changed = Signal(str)     # the user's words so far, live
    said_changed = Signal(str)      # the sentence Owen is speaking now
    settings_requested = Signal()   # emitted from any thread; opens the Control Center

    def attach(self, bus: StateBus) -> None:
        bus.on_state(lambda s: self.state_changed.emit(State(s).value))
        bus.on_level(lambda v: self.level_changed.emit(float(v)))
        bus.on_notify(lambda t: self.notified.emit(str(t)))
        if hasattr(bus, "on_words"):
            bus.on_words(lambda t: self.words_changed.emit(str(t)))
        if hasattr(bus, "on_said"):
            bus.on_said(lambda t: self.said_changed.emit(str(t)))


def _make_click_through(hwnd: int) -> None:
    if sys.platform != "win32":
        return
    GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = -20, 0x80000, 0x20, 0x80, 0x08000000
    user32 = ctypes.windll.user32
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    style = user32.GetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE)
    user32.SetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE,
                             style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)


class Overlay(QWidget):
    def __init__(self, fps: int = 30, options: Callable[[], dict] | None = None) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.state = State.IDLE
        self.level = 0.0          # smoothed speech level 0..1
        self._target_level = 0.0
        self.opacity = 0.0        # fades in/out
        self.words = ""           # the user's words so far, shown like subtitles while listening and thinking
        self.said = ""            # the sentence Owen is speaking, shown while he speaks
        self._options = options or (lambda: {})   # the ui: settings, read live (the Control Center changes them)
        self._t0 = time.monotonic()
        self._buf: QImage | None = None
        self._fit_screen()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(max(10, int(1000 / max(1, fps))))

    def _fit_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen:
            self.setGeometry(screen.geometry())

    def showEvent(self, event) -> None:  # noqa: ANN001, N802
        super().showEvent(event)
        _make_click_through(int(self.winId()))

    # ---- slots ----
    def set_words(self, text: str) -> None:
        self.words = " ".join(text.split())

    def set_said(self, text: str) -> None:
        self.said = " ".join(text.split())

    def set_state(self, value: str) -> None:
        self.state = State(value)
        if self.state == State.IDLE:
            self.words = self.said = ""
        if self.state != State.IDLE and not self.isVisible():
            self._fit_screen()
            self.show()

    def set_level(self, value: float) -> None:
        self._target_level = max(0.0, min(1.0, value * 8))   # speech RMS is small; scale up

    # ---- animation ----
    def _tick(self) -> None:
        target = 0.0 if self.state == State.IDLE else 1.0
        self.opacity += (target - self.opacity) * 0.15
        self.level += (self._target_level - self.level) * 0.35
        if self.state == State.IDLE and self.opacity < 0.02:
            self.opacity = 0.0
            if self.isVisible():
                self.hide()
            return
        self.update()

    def _thickness(self, t: float) -> float:
        base = {State.LISTENING: 8, State.THINKING: 7, State.SPEAKING: 7,
                State.CONFIRMING: 10, State.ERROR: 10}.get(self.state, 7)
        if self.state == State.SPEAKING:
            return base + 10 * self.level
        if self.state == State.LISTENING:
            return base + 6 * self.level + 1.0 * math.sin(t * 2.2)
        if self.state in (State.CONFIRMING, State.ERROR):
            return base + 3 * (0.5 + 0.5 * math.sin(t * (5 if self.state == State.ERROR else 3)))
        return base + 1.2 * math.sin(t * 1.6)

    def _wave(self, t: float) -> tuple[float, float]:
        """(amplitude 0..1, speed) of the ripple that travels around the frame."""
        if self.state == State.SPEAKING:
            return 0.12 + 0.18 * self.level, 0.18
        if self.state == State.THINKING:
            return 0.2, 0.25
        if self.state == State.LISTENING:
            return 0.1 + 0.15 * self.level, 0.12
        return 0.08, 0.1

    def _shimmer(self, p: QPainter, w: float, h: float, t: float,
                 thick: float, amp: float, speed: float) -> None:
        """A faint light that glides slowly around the inner edge."""
        ang = (-t * SHIMMER_SPEED) % 360.0
        g = QConicalGradient(QPointF(w / 2, h / 2), ang)
        peak = QColor(255, 255, 255)
        peak.setAlphaF(SHIMMER_ALPHA * self.opacity)
        clear = QColor(255, 255, 255, 0)
        for stop, c in ((0.0, peak), (0.07, clear), (0.93, clear), (1.0, peak)):
            g.setColorAt(stop, c)
        m = LAYERS[-1][0] * 1.2
        depth = lambda s: thick * m * (1.0 + amp * _ripple(s, t, speed))  # noqa: E731
        p.setBrush(QBrush(g))
        p.drawPath(_frame_path(w, h, depth, max_depth=thick * m * (1.0 + amp)))

    def paintEvent(self, _event) -> None:  # noqa: ANN001, N802
        if self.opacity <= 0.0:
            return
        t = time.monotonic() - self._t0
        a, b = COLOURS.get(self.state, COLOURS[State.LISTENING])
        w, h = float(self.width()), float(self.height())
        thick = self._thickness(t)
        amp, speed = self._wave(t)
        spin = 1.6 if self.state == State.THINKING else 0.5

        # The glow is soft, so draw it at reduced scale into a buffer and
        # upscale smoothly: ~4x fewer pixels to fill at full HD.
        sc = RENDER_SCALE
        bw, bh = max(1, int(w * sc)), max(1, int(h * sc))
        if self._buf is None or self._buf.size() != QSize(bw, bh):
            self._buf = QImage(bw, bh, QImage.Format_ARGB32_Premultiplied)
        self._buf.fill(Qt.transparent)
        # Colour sweeps smoothly around the screen centre.
        grad = QConicalGradient(QPointF(w / 2, h / 2), (t * spin * 60.0) % 360.0)
        p = QPainter(self._buf)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.scale(sc, sc)
        breath = 0.9 + 0.1 * math.sin(t * 1.3)     # gentle brightness pulse
        # Soft glow: several layers, wide and faint to thin and bright.
        for depth_mul, alpha in LAYERS:
            depth = lambda s, m=depth_mul: thick * m * (1.0 + amp * _ripple(s, t, speed))  # noqa: E731
            path = _frame_path(w, h, depth, max_depth=thick * depth_mul * (1.0 + amp))
            al = max(0.0, min(1.0, alpha * self.opacity * 1.6 * breath))
            for stop, c in ((0.0, a), (0.25, b), (0.5, a), (0.75, b), (1.0, a)):
                col = QColor(c)
                col.setAlphaF(al)
                grad.setColorAt(stop, col)
            p.setBrush(QBrush(grad))
            p.drawPath(path)
        self._shimmer(p, w, h, t, thick, amp, speed)
        p.end()
        out = QPainter(self)
        out.setRenderHint(QPainter.SmoothPixmapTransform)
        out.drawImage(QRectF(0, 0, w, h), self._buf)
        ui = self._options() or {}
        if self.said and self.state == State.SPEAKING and ui.get("captions_owen", True):
            self._subtitle(out, w, h, self.said, OWEN_TEXT)
        elif self.words and self.state in (State.LISTENING, State.THINKING) and ui.get("captions_you", True):
            self._subtitle(out, w, h, self.words, YOUR_TEXT)
        out.end()

    def _subtitle(self, p: QPainter, w: float, h: float, words: str, colour: QColor) -> None:
        """Words at the bottom of the screen, above the taskbar: the last few lines only. The user's are white,
        Owen's are tinted like his glow."""
        text = subtitle_text(words)
        font = QFont("Segoe UI", 15)
        p.setFont(font)
        p.setRenderHint(QPainter.Antialiasing)
        width = min(w * 0.6, 900.0)
        box = p.boundingRect(QRectF(0, 0, width, h), int(Qt.AlignCenter | Qt.TextWordWrap), text)
        screen = QGuiApplication.primaryScreen()
        bottom = h
        if screen:
            avail, full = screen.availableGeometry(), screen.geometry()
            bottom = float(avail.bottom() - full.top())
        pad = 14.0
        rect = QRectF((w - box.width()) / 2 - pad, bottom - box.height() - 2 * pad - 48,
                      box.width() + 2 * pad, box.height() + 2 * pad)
        back = QColor(10, 12, 20)
        back.setAlphaF(0.72 * self.opacity)
        p.setPen(Qt.NoPen)
        p.setBrush(back)
        p.drawRoundedRect(rect, 12, 12)
        fore = QColor(colour)
        fore.setAlphaF(min(1.0, self.opacity * 1.1))
        p.setPen(fore)
        p.drawText(rect.adjusted(pad, pad, -pad, -pad), int(Qt.AlignCenter | Qt.TextWordWrap), text)


INNER_RADIUS = 36.0   # px: rounded inner corners of the glow
RENDER_SCALE = 0.5    # glow buffer resolution vs screen
SAMPLES = 180         # points around the inner edge
SHIMMER_SPEED = 35.0  # degrees/s the travelling highlight moves
SHIMMER_ALPHA = 0.28  # its peak brightness (keep subtle)
# Many thin, faint layers stacked = smooth soft falloff (wide/faint -> thin/bright).
LAYERS = tuple((2.2 * (1 - i / 12) ** 1.6 + 0.35, 0.05 + 0.02 * i) for i in range(12))


SUBTITLE_CHARS = 220  # about three lines: older words scroll away
YOUR_TEXT = QColor(255, 255, 255)
OWEN_TEXT = QColor(150, 240, 225)


def subtitle_text(words: str, most: int = SUBTITLE_CHARS) -> str:
    """The end of what the user said, cut at a word, with … when the start is left out."""
    words = " ".join(words.split())
    if len(words) <= most:
        return words
    tail = words[-most:]
    return "…" + tail[tail.find(" ") + 1:] if " " in tail else "…" + tail


def _ripple(s: float, t: float, speed: float) -> float:
    """Smooth travelling wave in -1..1 for perimeter fraction s (0..1)."""
    x = 2 * math.pi * (s - t * speed)
    return 0.65 * math.sin(3 * x) + 0.35 * math.sin(5 * x + t * 1.3)


def _frame_path(w: float, h: float, depth, max_depth: float) -> QPainterPath:  # noqa: ANN001
    """Screen rectangle minus a rounded inner shape whose inset follows depth(s)."""
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    path.addRect(QRectF(0, 0, w, h))
    r = INNER_RADIUS + max_depth          # inset by d leaves corner radius r - d >= INNER_RADIUS
    r = min(r, w / 2 - 1, h / 2 - 1)
    poly = QPolygonF()
    for i in range(SAMPLES):
        s = i / SAMPLES
        x, y, nx, ny = _rrect_point(s, w, h, r)
        d = min(depth(s), r - 1)
        poly.append(QPointF(x + nx * d, y + ny * d))
    path.addPolygon(poly)
    path.closeSubpath()
    return path


def _rrect_point(s: float, w: float, h: float, r: float) -> tuple[float, float, float, float]:
    """Point and inward normal at fraction s along a rounded rect (0,0,w,h) of corner radius r."""
    sw, sh, arc = w - 2 * r, h - 2 * r, math.pi * r / 2
    pos = (s % 1.0) * 2 * (sw + sh + 2 * arc)
    # top edge, TR arc, right edge, BR arc, bottom edge, BL arc, left edge, TL arc
    corners = ((w - r, r, -math.pi / 2), (w - r, h - r, 0.0), (r, h - r, math.pi / 2), (r, r, math.pi))
    starts = ((r, 0.0, 1, 0), (w, r, 0, 1), (w - r, h, -1, 0), (0.0, h - r, 0, -1))
    lengths = (sw, sh, sw, sh)
    for k in range(4):
        if pos <= lengths[k]:
            x0, y0, dx, dy = starts[k]
            return x0 + dx * pos, y0 + dy * pos, -dy, dx
        pos -= lengths[k]
        if pos <= arc:
            cx, cy, a0 = corners[k]
            ang = a0 + pos / r
            ox, oy = math.cos(ang), math.sin(ang)
            return cx + ox * r, cy + oy * r, -ox, -oy
        pos -= arc
    return r, 0.0, 0.0, 1.0
