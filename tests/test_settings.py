from app import settings


def test_save_get_and_remove(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.delenv("SGNL_TEST_KEY", raising=False)
    assert settings.get("SGNL_TEST_KEY", "dflt") == "dflt"
    settings.save({"SGNL_TEST_KEY": " abc "})
    assert settings.get("SGNL_TEST_KEY") == "abc" and settings.source("SGNL_TEST_KEY") == "app"
    monkeypatch.setenv("SGNL_TEST_KEY", "fromenv")
    assert settings.get("SGNL_TEST_KEY") == "fromenv"           # environment wins
    monkeypatch.delenv("SGNL_TEST_KEY")
    settings.save({"SGNL_TEST_KEY": None})
    assert settings.get("SGNL_TEST_KEY") is None
