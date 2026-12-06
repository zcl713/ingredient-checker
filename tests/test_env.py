"""The app reads settings from a git-ignored .env file, like the README says."""
import os

from ingredient_checker.llm import load_env


def test_env_file_fills_in_settings_but_never_overrides_the_real_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# a comment\nGOOGLE_CLOUD_PROJECT=my-project\nINGREDIENT_LOCATION="us-east1"\nEMPTY=\nALREADY_SET=from-file\n')
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("INGREDIENT_LOCATION", raising=False)
    monkeypatch.delenv("EMPTY", raising=False)
    monkeypatch.setenv("ALREADY_SET", "from-shell")
    load_env(env)
    assert os.environ["GOOGLE_CLOUD_PROJECT"] == "my-project"
    assert os.environ["INGREDIENT_LOCATION"] == "us-east1"  # quotes stripped
    assert "EMPTY" not in os.environ                         # blank values are not settings
    assert os.environ["ALREADY_SET"] == "from-shell"


def test_a_missing_env_file_is_fine(tmp_path):
    load_env(tmp_path / "nope.env")
