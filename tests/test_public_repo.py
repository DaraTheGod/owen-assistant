"""The public repo holds nothing personal: the owner's settings live in config.local.yaml, keys in .env (both ignored)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

from owen.core import config

ROOT = Path(__file__).resolve().parent.parent


def test_the_public_config_has_no_personal_values():
    """A setting saved from the Control Center while running from source lands in config.yaml: this catches it."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["coding"]["project_dirs"] == []
    assert cfg["voice"].get("stt_vocabulary") in ([], None)
    assert cfg["voice"].get("input_device") is None
    assert not (cfg.get("alerts") or {}).get("vip")
    assert not str((cfg.get("assistant") or {}).get("weather_city") or cfg.get("weather_city") or "").strip()
    for key, value in cfg["llm"]["providers"].get("openrouter", {}).items():
        if "key" in key:
            assert str(value).startswith("${"), "keys come from .env"


def test_private_files_are_never_tracked():
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True).stdout.split("\n")
    for private in (".env", "PROFILE.md", "config.local.yaml"):
        assert private not in tracked
    assert not [f for f in tracked if f.startswith("data/")]
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for private in (".env", "PROFILE.md", "config.local.yaml", "data/"):
        assert private in ignored


def test_personal_settings_go_on_top_of_the_public_ones(tmp_path):
    (tmp_path / "config.yaml").write_text("coding:\n  project_dirs: []\n  agent: claude\nllm:\n  fast: x\n", encoding="utf-8")
    (tmp_path / "config.local.yaml").write_text("coding:\n  project_dirs: [D:/Mine]\n", encoding="utf-8")
    cfg = config.load_config(tmp_path / "config.yaml")
    assert cfg["coding"] == {"project_dirs": ["D:/Mine"], "agent": "claude"} and cfg["llm"] == {"fast": "x"}


def test_the_installer_has_the_same_version_as_owen():
    from owen import __version__
    iss = (ROOT / "packaging" / "owen.iss").read_text(encoding="utf-8")
    assert f"AppVersion={__version__}\n" in iss
    assert f"## [{__version__}]" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_settings_saved_from_a_checkout_stay_private(tmp_path):
    (tmp_path / ".git").mkdir()
    assert config.settings_file(tmp_path).name == "config.local.yaml"
    installed = tmp_path / "installed"
    installed.mkdir()
    assert config.settings_file(installed).name == "config.yaml"


def test_saving_to_the_local_file_makes_sections_and_keeps_the_rest(tmp_path):
    from owen.core.settings_io import save_local_values
    local = tmp_path / "config.local.yaml"
    save_local_values(local, {("coding", "project_dirs"): ["D:/Mine"]})
    save_local_values(local, {("llm", "routes", "control"): "some/model", ("voice", "speak"): False})
    data = yaml.safe_load(local.read_text(encoding="utf-8"))
    assert data == {"coding": {"project_dirs": ["D:/Mine"]}, "llm": {"routes": {"control": "some/model"}},
                    "voice": {"speak": False}}
    assert local.read_text(encoding="utf-8").startswith("# Your own settings")


def test_the_readme_and_security_policy_name_the_current_version():
    from owen import __version__
    assert f"(version {__version__})" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"(now {__version__})" in (ROOT / "SECURITY.md").read_text(encoding="utf-8")


def test_readme_pictures_exist():
    import re
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    pictures = re.findall(r"(docs/images/[\w.-]+)", readme)
    assert pictures and all((ROOT / p).is_file() for p in pictures)
