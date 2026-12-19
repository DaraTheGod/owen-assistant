"""A key in .env wins over an old one set in Windows' environment (the Control Center writes .env)."""
from __future__ import annotations

from owen.core import config


def test_env_file_beats_an_old_windows_variable(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("OWEN_TEST_KEY=new-key\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("llm:\n  api_key: ${OWEN_TEST_KEY}\n", encoding="utf-8")
    monkeypatch.setenv("OWEN_TEST_KEY", "old-expired-key")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    cfg = config.load_config()
    assert cfg["llm"]["api_key"] == "new-key"
