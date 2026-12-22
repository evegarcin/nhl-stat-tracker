"""Targeted player-detail enrichment from the official NHL.com API.

MoneyPuck's bio lookup is missing birth dates/countries for a little over 100
players (including some active players), and draft names occasionally differ
from common names. Fetching the NHL player landing JSON only for those missing
or ambiguous players gives authoritative birth dates and draft details without
making thousands of requests.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pandas as pd

from .clean import normalize_team_code
from .download import DownloadError, PayloadError, PoliteDownloader, _atomic_write, _sha256
from .validation import _utc_now

LOGGER = logging.getLogger(__name__)

PLAYER_SCHEMA_VERSION = 1
PLAYER_API_TEMPLATE = "https://api-web.nhle.com/v1/player/{player_id}/landing"
PLAYER_USER_AGENT = (
    "nhl-stat-tracker/0.2 (personal, non-commercial research; "
    "polite cached downloader for the official NHL API)"
)
PLAYER_COLUMNS = [
    "player_id",
    "nhl_name",
    "birth_date",
    "birth_year",
    "birth_country",
    "position",
    "height_inches",
    "weight_lbs",
    "shoots_catches",
    "draft_year",
    "draft_round",
    "draft_pick_in_round",
    "draft_overall_pick",
    "draft_team_abbrev",
]


def _player_url(player_id: int) -> str:
    return PLAYER_API_TEMPLATE.format(player_id=int(player_id))


def _localized(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("default") or next(
            (v for v in value.values() if isinstance(v, str) and v), None
        )
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def validate_player_data(content: bytes, player_id: int) -> dict:
    """Validate one NHL player landing JSON response and return it."""
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PayloadError(f"invalid JSON for player {player_id}: {exc}") from exc
    if not isinstance(data, dict):
        raise PayloadError(f"player {player_id}: response is not a JSON object")
    if int(data.get("playerId", -1)) != int(player_id):
        raise PayloadError(
            f"player {player_id}: response playerId is {data.get('playerId')!r}"
        )
    return data


def _entry_for_player(
    player_id: int, content: bytes, headers: dict, downloaded_at: str
) -> dict:
    logical = f"players/{int(player_id)}.json"
    return {
        "logical_name": logical,
        "raw_path": logical,
        "player_id": int(player_id),
        "url": _player_url(player_id),
        "bytes": len(content),
        "sha256": _sha256(content),
        "content_type": headers.get("content_type") or headers.get("Content-Type"),
        "last_modified": headers.get("last_modified") or headers.get("Last-Modified"),
        "downloaded_at_utc": downloaded_at,
    }


def _read_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text())
        return manifest if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return None


def _valid_cached_entry(entry: dict, raw_dir: Path) -> bytes | None:
    try:
        path = raw_dir / entry["raw_path"]
        if not path.is_file():
            return None
        content = path.read_bytes()
        if len(content) != entry.get("bytes") or _sha256(content) != entry.get("sha256"):
            return None
        validate_player_data(content, int(entry["player_id"]))
        return content
    except (KeyError, OSError, PayloadError, TypeError, ValueError):
        return None


def download_player_details(
    raw_dir: Path,
    player_ids: list[int] | set[int],
    *,
    refresh: bool = False,
    delay: float = 1.2,
    timeout: float = 60.0,
    max_retries: int = 4,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Ensure player landing JSON is cached for the requested player IDs.

    Only missing or invalid files are fetched. Failed players are recorded in
    the manifest's ``unavailable`` map so a repeat build does not hammer the API
    for a player it cannot resolve.
    """
    raw_dir = Path(raw_dir)
    manifest_path = raw_dir / "manifest.json"
    old = _read_manifest(manifest_path) or {}
    requested = sorted({int(pid) for pid in player_ids})

    entries_by_id: dict[int, dict] = {}
    for entry in old.get("files", []):
        if not isinstance(entry, dict) or entry.get("player_id") is None:
            continue
        pid = int(entry["player_id"])
        if _valid_cached_entry(entry, raw_dir) is not None:
            entries_by_id[pid] = entry
        elif pid in requested or refresh:
            LOGGER.info("Cached player detail invalid, will refresh: %s", pid)

    unavailable: dict[str, str] = dict(old.get("unavailable", {}))
    if refresh:
        for pid in requested:
            unavailable.pop(str(pid), None)

    to_fetch = []
    for pid in requested:
        if pid in entries_by_id and not refresh:
            continue
        if not refresh and str(pid) in unavailable:
            continue
        to_fetch.append(pid)

    if not to_fetch and manifest_path.is_file() and old:
        LOGGER.info("Using cached NHL player detail files (no network requests)")
        return old

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        user_agent=PLAYER_USER_AGENT,
        sleep=sleep,
    )
    for pid in to_fetch:
        LOGGER.info("Fetching NHL player detail %s", pid)
        try:
            content, headers = downloader.get(_player_url(pid), expect="json")
            validate_player_data(content, pid)
        except (DownloadError, PayloadError) as exc:
            LOGGER.warning("NHL player detail %s unavailable: %s", pid, exc)
            unavailable[str(pid)] = str(exc)
            continue
        _atomic_write(raw_dir / "players" / f"{pid}.json", content)
        entries_by_id[pid] = _entry_for_player(pid, content, headers, _utc_now())
        unavailable.pop(str(pid), None)

    manifest = {
        "schema_version": PLAYER_SCHEMA_VERSION,
        "source_name": "NHL.com (official NHL API)",
        "source_url": "https://api-web.nhle.com/v1/player/{player_id}/landing",
        "downloaded_at_utc": _utc_now(),
        "player_ids": sorted(entries_by_id),
        "unavailable": unavailable,
        "files": [entries_by_id[pid] for pid in sorted(entries_by_id)],
    }
    _atomic_write(
        manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    )
    LOGGER.info(
        "NHL player details cached: %d files (%d unavailable)",
        len(entries_by_id),
        len(unavailable),
    )
    return manifest


def load_player_details(raw_dir: Path, manifest: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """Flatten cached player landing JSON into one row per fetched player."""
    raw_dir = Path(raw_dir)
    if manifest is None:
        manifest_path = raw_dir / "manifest.json"
        if not manifest_path.is_file():
            return pd.DataFrame(columns=PLAYER_COLUMNS), {
                "source_name": "NHL.com (official NHL API)",
                "players": 0,
                "unavailable": {},
            }
        manifest = json.loads(manifest_path.read_text())

    records = []
    for entry in manifest.get("files", []):
        pid = int(entry["player_id"])
        path = raw_dir / entry["raw_path"]
        data = validate_player_data(path.read_bytes(), pid)
        first = _localized(data.get("firstName"))
        last = _localized(data.get("lastName"))
        birth_date = data.get("birthDate")
        draft = data.get("draftDetails") if isinstance(data.get("draftDetails"), dict) else {}
        team_abbrev = draft.get("teamAbbrev")
        records.append(
            {
                "player_id": pid,
                "nhl_name": " ".join(p for p in (first, last) if p) or None,
                "birth_date": birth_date,
                "birth_year": int(str(birth_date)[:4]) if birth_date else None,
                "birth_country": data.get("birthCountry"),
                "position": data.get("position"),
                "height_inches": data.get("heightInInches"),
                "weight_lbs": data.get("weightInPounds"),
                "shoots_catches": data.get("shootsCatches"),
                "draft_year": draft.get("year"),
                "draft_round": draft.get("round"),
                "draft_pick_in_round": draft.get("pickInRound"),
                "draft_overall_pick": draft.get("overallPick"),
                "draft_team_abbrev": normalize_team_code(team_abbrev) if team_abbrev else None,
            }
        )

    details = pd.DataFrame(records, columns=PLAYER_COLUMNS)
    for column in (
        "birth_year",
        "height_inches",
        "weight_lbs",
        "draft_year",
        "draft_round",
        "draft_pick_in_round",
        "draft_overall_pick",
    ):
        details[column] = pd.to_numeric(details[column], errors="coerce").astype("Int64")
    for column in (
        "nhl_name",
        "birth_date",
        "birth_country",
        "position",
        "shoots_catches",
        "draft_team_abbrev",
    ):
        details[column] = details[column].astype(object).where(details[column].notna(), None)
    details = details.sort_values("player_id").reset_index(drop=True)
    meta = {
        "source_name": "NHL.com (official NHL API)",
        "source_url": manifest.get("source_url"),
        "downloaded_at_utc": manifest.get("downloaded_at_utc"),
        "players": int(len(details)),
        "unavailable": manifest.get("unavailable", {}),
    }
    return details, meta


def fill_missing_bio_fields(players: pd.DataFrame, details: pd.DataFrame) -> pd.DataFrame:
    """Fill missing bio fields in MoneyPuck players using NHL player details."""
    out = players.copy()
    if details is None or details.empty:
        return out
    fields = (
        ("birth_date", "birth_date"),
        ("birth_year", "birth_year"),
        ("birth_country", "nationality"),
        ("position", "position"),
        ("position", "primary_position"),
        ("height_inches", "height_inches"),
        ("weight_lbs", "weight_lbs"),
        ("shoots_catches", "shoots_catches"),
    )
    detail_by_id = details.set_index("player_id").to_dict("index")
    for index, row in out.iterrows():
        detail = detail_by_id.get(int(row["player_id"]))
        if not detail:
            continue
        for source_column, target_column in fields:
            if target_column not in out.columns:
                continue
            current = out.at[index, target_column]
            value = detail.get(source_column)
            if (current is None or pd.isna(current)) and value is not None and not pd.isna(value):
                out.at[index, target_column] = value
    # Ensure integer-like columns stay nullable integers after piecewise updates.
    for column in ("birth_year", "height_inches", "weight_lbs"):
        if column in out.columns:
            out[column] = pd.to_numeric(out[column], errors="coerce").astype("Int64")
    return out
