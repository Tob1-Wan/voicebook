import pytest

from voicebook import paths


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Jeder Test bekommt einen eigenen data-Ordner."""
    d = tmp_path / "data"
    for name, sub in [("DATA_DIR", ""), ("RECORDINGS_DIR", "recordings"), ("VOICES_DIR", "voices"),
                      ("SOUNDS_DIR", "sounds"), ("MODELS_DIR", "models")]:
        monkeypatch.setattr(paths, name, d / sub if sub else d)
    monkeypatch.setattr(paths, "DB_FILE", d / "voicebook.json")
    monkeypatch.setattr(paths, "SETTINGS_FILE", d / "settings.json")
    paths.ensure_dirs()
    return d
