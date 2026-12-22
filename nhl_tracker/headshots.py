"""Lazy cached NHL.com player headshots.

Headshots are served from the official NHL asset host
(`https://assets.nhle.com/mugs/nhl/latest/{player_id}.png`) and cached under
`data/raw/headshots/{player_id}.png` with a manifest. They are fetched on
demand when a player profile requests one, so we only make requests for
players actually viewed instead of scraping thousands of images upfront.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .download import (
    PayloadError,
    PoliteDownloader,
    _atomic_write,
    _sha256,
    validate_payload,
)

LOGGER = logging.getLogger(__name__)

HEADSHOT_SCHEMA_VERSION = 1
HEADSHOT_URL_TEMPLATE = "https://assets.nhle.com/mugs/nhl/latest/{player_id}.png"
HEADSHOT_USER_AGENT = (
    "nhl-stat-tracker/0.5 (personal, non-commercial research; "
    "lazy cached NHL.com player headshots)"
)
_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def headshot_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "raw" / "headshots"


def headshot_path(data_dir: Path, player_id: int) -> Path:
    return headshot_dir(data_dir) / f"{int(player_id)}.png"


def _is_valid_image_file(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        validate_payload(path.read_bytes(), "image")
        return True
    except (OSError, PayloadError):
        return False


def _read_manifest(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def fetch_headshot(
    player_id: int,
    data_dir: Path,
    *,
    delay: float = 0.0,
    timeout: float = 15.0,
    force: bool = False,
    session=None,
    sleep=time.sleep,
) -> Path:
    """Return the local cached headshot path, downloading it once if needed."""
    player_id = int(player_id)
    directory = headshot_dir(data_dir)
    path = headshot_path(data_dir, player_id)
    if not force and _is_valid_image_file(path):
        return path
    with _LOCK:
        if not force and _is_valid_image_file(path):
            return path
        directory.mkdir(parents=True, exist_ok=True)
        url = HEADSHOT_URL_TEMPLATE.format(player_id=player_id)
        downloader = PoliteDownloader(
            delay=delay,
            timeout=timeout,
            max_retries=2,
            session=session,
            user_agent=HEADSHOT_USER_AGENT,
            sleep=sleep,
        )
        content, headers = downloader.get(url, expect="image")
        validate_payload(content, "image")
        _atomic_write(path, content)
        manifest_path = directory / "manifest.json"
        manifest = _read_manifest(manifest_path)
        entries = {
            int(entry["player_id"]): entry
            for entry in manifest.get("files", [])
            if isinstance(entry, dict) and entry.get("player_id") is not None
        }
        entries[player_id] = {
            "player_id": player_id,
            "logical_name": path.name,
            "raw_path": path.name,
            "url": url,
            "bytes": len(content),
            "sha256": _sha256(content),
            "content_type": headers.get("content_type"),
            "last_modified": headers.get("last_modified"),
            "downloaded_at_utc": _utc_now(),
        }
        manifest = {
            "schema_version": HEADSHOT_SCHEMA_VERSION,
            "source_name": "NHL.com (assets.nhle.com headshots)",
            "source_url": HEADSHOT_URL_TEMPLATE,
            "downloaded_at_utc": _utc_now(),
            "files": [entries[key] for key in sorted(entries)],
        }
        _atomic_write(
            manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
        )
        return path
