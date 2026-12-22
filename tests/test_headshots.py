"""Tests for lazily cached NHL.com player headshots."""

import base64
import json
from pathlib import Path

import pytest

from nhl_tracker.download import PayloadError, validate_payload
from nhl_tracker.headshots import fetch_headshot, headshot_path

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9cS2cAAAAASUVORK5CYII="
)


class _FakeResponse:
    def __init__(self, content: bytes, status_code: int = 200):
        self.content = content
        self.status_code = status_code
        self.headers = {"Content-Type": "image/png", "Last-Modified": "Tue, 22 Dec 2026 00:00:00 GMT"}


class _FakeSession:
    def __init__(self, response: _FakeResponse):
        self.response = response
        self.calls: list[str] = []
        self.headers = {}

    def get(self, url, **_kwargs):
        self.calls.append(url)
        return self.response


def test_image_payload_validation():
    assert validate_payload(PNG_BYTES, "image") is None
    with pytest.raises(PayloadError):
        validate_payload(b"<html>not an image</html>", "image")
    with pytest.raises(PayloadError):
        validate_payload(b"", "image")


def test_fetch_headshot_caches_locally(tmp_path):
    session = _FakeSession(_FakeResponse(PNG_BYTES))
    path = fetch_headshot(8478402, tmp_path, session=session, delay=0.0)
    assert path == headshot_path(tmp_path, 8478402)
    assert path.read_bytes() == PNG_BYTES
    assert len(session.calls) == 1
    assert session.calls[0] == "https://assets.nhle.com/mugs/nhl/latest/8478402.png"

    manifest = json.loads((path.parent / "manifest.json").read_text())
    assert manifest["files"][0]["player_id"] == 8478402
    assert manifest["files"][0]["bytes"] == len(PNG_BYTES)

    # Second call is served from the local cache with no network request.
    path2 = fetch_headshot(8478402, tmp_path, session=session, delay=0.0)
    assert path2 == path
    assert len(session.calls) == 1


def test_headshot_web_route_serves_cached_file(tmp_path, monkeypatch):
    from nhl_tracker.web import create_app

    db_path = Path("data/nhl.db")
    if not db_path.is_file():
        pytest.skip("Run `python -m nhl_tracker build` first")

    cached = tmp_path / "8478402.png"
    cached.write_bytes(PNG_BYTES)
    monkeypatch.setattr("nhl_tracker.web.fetch_headshot", lambda pid, data_dir: cached)
    app = create_app(
        db_path=db_path,
        root_dir=Path(__file__).resolve().parent.parent,
        data_dir=tmp_path,
    )
    client = app.test_client()
    response = client.get("/api/players/8478402/headshot")
    assert response.status_code == 200
    assert response.data == PNG_BYTES
    assert response.mimetype == "image/png"
    assert client.get("/api/players/999999999/headshot").status_code == 404
