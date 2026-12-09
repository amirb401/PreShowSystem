from pathlib import Path


def test_env_example_lists_settings():
    t = Path(".env.example").read_text(encoding="utf-8")
    for k in ("MAIGRET_CMD=", "NUMINT_CMD=", "GHUNT_CMD=", "ENABLE_GRAVATAR=true", "ENABLE_WAYBACK=true",
              "ANTHROPIC_BASE_URL=", "GEMINI_BASE_URL="):
        assert k in t


def test_render_yaml_hosted_flags():
    t = Path("render.yaml").read_text(encoding="utf-8")
    assert "key: HOSTED" in t and "key: ENABLE_WAYBACK" in t and "key: ENABLE_GRAVATAR" in t
    assert "ALLOW_SERVER_KEYS" in t


def test_readme_mentions_d3_and_tools():
    t = Path("README.md").read_text(encoding="utf-8")
    assert "setup_tools.ps1" in t and ".env" in t
