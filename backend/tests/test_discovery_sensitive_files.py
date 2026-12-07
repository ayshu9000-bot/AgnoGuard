from pathlib import Path

from app.products import discovery


def test_sensitive_file_contents_are_not_read(monkeypatch, tmp_path: Path):
    secret = tmp_path / ".env"
    template = tmp_path / ".env.example"
    source = tmp_path / "settings.py"
    secret.write_text("PAYMENT_TOKEN=private-value", encoding="utf-8")
    template.write_text("PUBLIC_API_URL=https://example.invalid", encoding="utf-8")
    source.write_text("TOKEN = os.getenv('SERVICE_TOKEN')", encoding="utf-8")
    read_paths: list[Path] = []
    original = discovery._read_text

    def track(path: Path):
        read_paths.append(path)
        return original(path)

    monkeypatch.setattr(discovery, "_read_text", track)

    result = discovery._env_vars([secret, template, source])

    assert secret not in read_paths
    assert "PAYMENT_TOKEN" not in result
    assert "SERVICE_TOKEN" in result

