"""Owen entry point.

    python main.py                  voice mode with overlay + tray (default)
    python main.py --text           chat in the terminal (no mic, no UI)
    python main.py --setup          download models and check the LLM key
    python main.py --install-startup / --remove-startup
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import threading

from owen.core.config import load_config, setup_logging

log = logging.getLogger("owen")


def run_setup(cfg: dict) -> int:
    from owen.llm.client import _selftest
    ok = True
    print("1/3 Checking the LLM (OpenRouter)...")
    try:
        print("    ", asyncio.run(_selftest(cfg["llm"])))
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"    FAILED: {e}\n    -> put OPENROUTER_API_KEY in .env")
    print("2/3 Wake-word models...")
    try:
        from owen.core.config import ROOT
        from owen.voice.wakeword import ensure_feature_models, resolve_model
        ensure_feature_models()
        v = cfg.get("voice", {})
        if resolve_model(v.get("wake_model", "models/hey_owen.onnx"), ROOT):
            print("     ok")
        else:
            print(f"     no {v.get('wake_model')} yet - train it (docs/wake-word.md); "
                  f"meanwhile press {v.get('ptt_hotkey', 'ctrl+alt+o')} to talk")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"    FAILED: {e}")
    print("3/3 Speech-to-text model (first run downloads ~500 MB)...")
    try:
        from owen.voice.stt import STT
        v = cfg.get("voice", {})
        stt = STT(v.get("stt_model", "small.en"), v.get("stt_device", "auto"))
        print(f"     ok ({stt.device})" if hasattr(stt, "device") else "     ok")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"    FAILED: {e}")
    print("All good." if ok else "Some checks failed - see above.")
    return 0 if ok else 1


def run_gui(cfg: dict) -> int:
    import builtins
    plain_import = builtins.__import__
    from owen.core.app import Owen                # before Qt, which makes every later import slower
    import edge_tts  # noqa: F401
    import miniaudio  # noqa: F401
    import sounddevice  # noqa: F401
    from PySide6.QtWidgets import QApplication
    builtins.__import__ = plain_import            # Qt's version reads source files for an option that isn't used here

    from owen.ui.overlay import Bridge, Overlay
    from owen.ui.tray import Tray

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    owen = Owen(cfg)
    bridge = Bridge()
    bridge.attach(owen.bus)

    overlay = None
    if cfg.get("ui", {}).get("overlay", True):
        overlay = Overlay(fps=cfg.get("ui", {}).get("fps", 30), options=lambda: owen.cfg.get("ui", {}))
        bridge.state_changed.connect(overlay.set_state)
        bridge.level_changed.connect(overlay.set_level)
        bridge.words_changed.connect(overlay.set_words)
        bridge.said_changed.connect(overlay.set_said)

    def on_mute(muted: bool) -> None:
        (owen.mic_muted.set if muted else owen.mic_muted.clear)()
        log.info("mic %s", "muted" if muted else "unmuted")

    def on_quit() -> None:
        owen.stop()
        app.quit()

    from owen.ui.control_center import ControlCenter

    cc: ControlCenter | None = None

    def open_cc() -> None:
        nonlocal cc
        cc = cc or ControlCenter(owen)
        cc.open()

    bridge.settings_requested.connect(open_cc)
    owen.on_open_settings = bridge.settings_requested.emit   # safe from the asyncio thread

    tray = Tray(on_mute, on_quit, open_cc)
    bridge.state_changed.connect(tray.set_state)
    bridge.notified.connect(tray.show_message)
    tray.show()

    def voice_loop() -> None:
        try:
            asyncio.run(owen.run_voice())
            log.info("voice loop ended (stopping=%s)", owen.stopping.is_set())
        except BaseException:
            log.exception("voice loop crashed")
            raise

    worker = threading.Thread(target=voice_loop, name="owen-loop", daemon=True)
    worker.start()
    app.aboutToQuit.connect(owen.stop)
    # Ctrl+C in the terminal: Qt blocks Python's signal handling unless the interpreter gets a turn.
    import signal

    from PySide6.QtCore import QTimer
    def on_sigint(*_: object) -> None:
        log.info("Ctrl+C - quitting")
        on_quit()

    signal.signal(signal.SIGINT, on_sigint)
    tick = QTimer()
    tick.timeout.connect(lambda: None)
    tick.start(250)
    code = app.exec()
    log.info("Owen closing (Qt exit code %s)", code)
    worker.join(timeout=3)
    return code


def _keep_prints() -> None:
    """Installed Owen.exe has no console: send what Owen prints (replies, heard text) to
    data/transcript.txt so it can still be read and copied."""
    if sys.stdout is not None:
        return
    from owen.core.config import DATA
    f = open(DATA / "transcript.txt", "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - process lifetime
    sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Owen voice assistant")
    p.add_argument("--text", action="store_true", help="chat in the terminal")
    p.add_argument("--setup", action="store_true", help="download models and test the API key")
    p.add_argument("--install-startup", action="store_true", help="start Owen when you log in")
    p.add_argument("--remove-startup", action="store_true", help="stop starting at login")
    p.add_argument("--debug", action="store_true")
    args = p.parse_args(argv)

    setup_logging(logging.DEBUG if args.debug else logging.INFO)
    _keep_prints()

    if args.install_startup:
        from owen.core.startup import install_startup
        print(f"Installed: {install_startup()}")
        return 0
    if args.remove_startup:
        from owen.core.startup import remove_startup
        print("Removed." if remove_startup() else "It wasn't installed.")
        return 0

    cfg = load_config()
    if args.setup:
        return run_setup(cfg)
    if args.text:
        from owen.core.app import Owen
        asyncio.run(Owen(cfg).run_text())
        return 0

    from owen.core.startup import acquire_single_instance
    if not acquire_single_instance():
        log.warning("Owen is already running")
        return 0
    return run_gui(cfg)


if __name__ == "__main__":
    sys.exit(main())
