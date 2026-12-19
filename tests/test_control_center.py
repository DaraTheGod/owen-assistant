"""The Control Center opens (off-screen, fake Owen); the model check and the About you page work on temp files."""
from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QPushButton  # noqa: E402


@pytest.fixture
def center(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    if not isinstance(app, QApplication):
        pytest.skip("a GUI-less Qt app is already running in this test run")
    from owen.ui import control_center as cc
    monkeypatch.setattr(cc, "CONFIG", tmp_path / "config.local.yaml")
    monkeypatch.setattr(cc, "ENV", tmp_path / ".env")
    monkeypatch.setattr(cc, "DATA", tmp_path)
    owen = MagicMock()
    owen.cfg = {"llm": {"providers": {"openrouter": {"base_url": "https://openrouter.ai/api/v1"}},
                        "routes": {"fast": "meta/muse-ember-1.1"}, "monthly_budget_usd": 5},
                "agent": {}, "voice": {}, "assistant": {}, "skills": {}, "ui": {}, "proactive": {}}
    owen.vcfg = {}
    owen.tools.tools = {}
    owen.profile = SimpleNamespace(path=tmp_path / "PROFILE.md")
    w = cc.ControlCenter(owen)
    yield w, owen, tmp_path
    w.close()
    w.deleteLater()


def test_it_opens_with_the_new_pages(center):
    w, _, _ = center
    names = [w.nav.item(i).text() for i in range(w.nav.count())]
    assert names[:3] == ["Dashboard", "General", "About you"] and "AI models" in names


def test_a_model_of_a_provider_not_set_up_is_refused(center):
    w, owen, _ = center
    assert "isn't set up" in w._check_models({("llm", "routes", "fast"): "deepseek:deepseek-chat"})
    owen.cfg["llm"]["providers"]["deepseek"] = {}
    assert w._check_models({("llm", "routes", "fast"): "deepseek:deepseek-chat"}) is None
    assert w._check_models({("llm", "routes", "fast"): "qwen/qwen4-max"}) is None


def _about_page(w):
    page = w.stack.widget([w.nav.item(i).text() for i in range(w.nav.count())].index("About you"))
    box = page.findChild(QPlainTextEdit)
    save = [b for b in page.findChildren(QPushButton) if b.text() == "Save"][0]
    return box, save


def test_about_you_starts_from_a_template_and_saves_to_the_profile(center):
    w, owen, tmp = center
    box, save = _about_page(w)
    assert box.toPlainText().startswith("# About me")
    box.setPlainText("# About me\nName: Sam\nI never want you to type my passwords.")
    save.click()
    assert (tmp / "PROFILE.md").read_text(encoding="utf-8").startswith("# About me\nName: Sam")
    owen.bus.notify.assert_called()


def test_about_you_refuses_a_real_secret(center, monkeypatch):
    w, _, tmp = center
    from owen.ui import control_center as cc
    warned = []
    monkeypatch.setattr(cc.QMessageBox, "warning", lambda *a: warned.append(a[2]))
    box, save = _about_page(w)
    box.setPlainText("Name: Sam\nmy card 4111 1111 1111 1111")
    save.click()
    assert warned and not (tmp / "PROFILE.md").exists()
