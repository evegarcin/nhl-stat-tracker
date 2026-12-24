"""NHL.com historical player bios for draft-pick birth dates.

The official NHL Stats API ``/{skater,goalie}/bios`` report exposes birth
dates and draft details for every player who appeared in a season. Pulling it
season by season covers drafted players who never played in MoneyPuck's
2008-09+ window, which is why draft picks previously lacked birth dates even
after MoneyPuck players were enriched. Responses are cached per season/group
under ``data/raw/nhl_bios`` with a SHA-256 manifest.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
import requests

from .download import (
    PayloadError,
    PoliteDownloader,
    _atomic_write,
    _sha256,
)
from .nhl_draft import normalize_person_name, person_name_keys, position_group
from .nhl_players import (
    PLAYER_API_TEMPLATE,
    PLAYER_SCHEMA_VERSION,
    PLAYER_USER_AGENT,
    _entry_for_player,
    _valid_cached_entry,
    load_player_details,
    validate_player_data,
)

LOGGER = logging.getLogger(__name__)

BIOS_SCHEMA_VERSION = 1
BIOS_API_TEMPLATE = "https://api.nhle.com/stats/rest/en/{group}/bios"
BIOS_USER_AGENT = (
    "nhl-stat-tracker/0.4 (personal, non-commercial research; "
    "cached NHL stats bios for historical draft birth dates)"
)
SEARCH_API_URL = "https://search.d3.nhle.com/api/v1/search/player"
SEARCH_USER_AGENT = (
    "nhl-stat-tracker/0.4 (personal, non-commercial research; "
    "cached NHL.com player search index for draft-pick bios)"
)
DRAFT_BIO_COLUMNS = [
    "nhl_player_id",
    "birth_date",
    "birth_year",
    "birth_date_source",
]
PLACEHOLDER_PICK_NAMES = {"VOID", "FORFEITED"}
BIOS_COLUMNS = [
    "player_id",
    "full_name",
    "birth_date",
    "birth_year",
    "birth_country",
    "position",
    "height_inches",
    "weight_lbs",
    "shoots_catches",
    "draft_year",
    "draft_round",
    "draft_overall_pick",
    "first_season_id",
    "last_season_id",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row_name(row: dict) -> str | None:
    if row.get("skaterFullName"):
        return str(row["skaterFullName"]).strip() or None
    if row.get("goalieFullName"):
        return str(row["goalieFullName"]).strip() or None
    first = str(row.get("firstName") or "").strip()
    last = str(row.get("lastName") or "").strip()
    name = f"{first} {last}".strip()
    return name or None


def _bios_page_url(
    group: str,
    season_start: int,
    start: int,
    limit: int = 100,
) -> str:
    season_id = f"{int(season_start)}{int(season_start) + 1}"
    params = {
        "isAggregate": "false",
        "isGame": "false",
        "sort": '[{"property":"playerId","direction":"ASC"}]',
        "start": int(start),
        "limit": int(limit),
        "cayenneExp": (
            f"gameTypeId=2 and seasonId<={season_id} and seasonId>={season_id}"
        ),
    }
    return f"{BIOS_API_TEMPLATE.format(group=group)}?{urlencode(params)}"


def _validate_bios_response(content: bytes, group: str, season_start: int) -> dict:
    try:
        data = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PayloadError(
            f"invalid bios JSON for {group} {season_start}: {exc}"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise PayloadError(
            f"bios response for {group} {season_start} has no data list"
        )
    if "total" not in data:
        raise PayloadError(
            f"bios response for {group} {season_start} has no total"
        )
    return data


def _read_manifest(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _cached_entry_valid(entry: dict, raw_dir: Path) -> bool:
    try:
        path = raw_dir / entry["raw_path"]
        content = path.read_bytes()
        if len(content) != int(entry.get("bytes", -1)):
            return False
        if _sha256(content) != entry.get("sha256"):
            return False
        parsed = json.loads(content)
        return isinstance(parsed, dict) and isinstance(parsed.get("rows"), list)
    except (KeyError, OSError, TypeError, ValueError):
        return False


def _write_manifest(path: Path, manifest: dict) -> None:
    _atomic_write(
        path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    )


def download_historical_bios(
    raw_dir: Path,
    *,
    min_start_year: int = 1967,
    max_start_year: int = 2026,
    refresh: bool = False,
    delay: float = 0.35,
    timeout: float = 40.0,
    max_retries: int = 4,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Fetch and cache NHL stats bios for every season/group (resumable)."""
    raw_dir = Path(raw_dir)
    manifest_path = raw_dir / "manifest.json"
    old = _read_manifest(manifest_path)
    entries: dict[str, dict] = {}
    for entry in old.get("files", []):
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "")
        if key and _cached_entry_valid(entry, raw_dir):
            entries[key] = entry

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        user_agent=BIOS_USER_AGENT,
        sleep=sleep,
    )
    warnings: list[str] = []
    changed = False
    for season_start in range(int(min_start_year), int(max_start_year) + 1):
        season_id = f"{season_start}{season_start + 1}"
        for group in ("skater", "goalie"):
            key = f"{season_id}_{group}"
            if not refresh and key in entries:
                continue
            rows: list[dict] = []
            start = 0
            total = 0
            pages = 0
            while True:
                url = _bios_page_url(group, season_start, start=start, limit=100)
                content, headers = downloader.get(url, expect="json")
                payload = _validate_bios_response(content, group, season_start)
                batch = payload["data"]
                total = int(payload.get("total") or 0)
                if not isinstance(batch, list):
                    raise PayloadError(
                        f"bios data for {group} {season_start} is not a list"
                    )
                rows.extend(batch)
                pages += 1
                start += len(batch)
                if not batch or start >= total or pages > 200:
                    break
            if len(rows) < total:
                warnings.append(
                    f"bios {group} {season_start}: fetched {len(rows)} of {total} rows"
                )
            rel_path = Path("seasons") / f"{season_id}_{group}.json"
            output = {
                "season_start": season_start,
                "season_id": season_id,
                "group": group,
                "total": total,
                "rows": rows,
            }
            encoded = (json.dumps(output) + "\n").encode("utf-8")
            _atomic_write(raw_dir / rel_path, encoded)
            entries[key] = {
                "key": key,
                "season_start": season_start,
                "season_id": season_id,
                "group": group,
                "raw_path": str(rel_path),
                "url": BIOS_API_TEMPLATE.format(group=group),
                "bytes": len(encoded),
                "sha256": _sha256(encoded),
                "rows": len(rows),
                "total": total,
                "pages": pages,
                "content_type": headers.get("content_type")
                or headers.get("Content-Type"),
                "downloaded_at_utc": _utc_now(),
            }
            changed = True
            LOGGER.info(
                "Cached NHL stats bios %s %s: %d rows across %d page(s)",
                season_id,
                group,
                len(rows),
                pages,
            )
            manifest = {
                "schema_version": BIOS_SCHEMA_VERSION,
                "source_name": "NHL.com (official NHL Stats API)",
                "source_url": BIOS_API_TEMPLATE,
                "downloaded_at_utc": _utc_now(),
                "min_start_year": int(min_start_year),
                "max_start_year": int(max_start_year),
                "warnings": warnings,
                "files": [entries[key] for key in sorted(entries)],
            }
            _write_manifest(manifest_path, manifest)

    if not changed and manifest_path.is_file() and old:
        LOGGER.info("Using cached NHL stats bios (no network requests)")
        return old
    manifest = {
        "schema_version": BIOS_SCHEMA_VERSION,
        "source_name": "NHL.com (official NHL Stats API)",
        "source_url": BIOS_API_TEMPLATE,
        "downloaded_at_utc": _utc_now(),
        "min_start_year": int(min_start_year),
        "max_start_year": int(max_start_year),
        "warnings": warnings,
        "files": [entries[key] for key in sorted(entries)],
    }
    _write_manifest(manifest_path, manifest)
    return manifest


def load_historical_bios(
    raw_dir: Path, manifest: dict | None = None
) -> tuple[pd.DataFrame, dict]:
    """Flatten cached season bios into one row per unique NHL player."""
    raw_dir = Path(raw_dir)
    if manifest is None:
        manifest_path = raw_dir / "manifest.json"
        if not manifest_path.is_file():
            return pd.DataFrame(columns=BIOS_COLUMNS), {
                "source_name": "NHL.com (official NHL Stats API)",
                "players": 0,
                "warnings": [],
            }
        manifest = json.loads(manifest_path.read_text())

    by_player: dict[int, dict] = {}
    for entry in manifest.get("files", []):
        try:
            data = json.loads((raw_dir / entry["raw_path"]).read_text())
        except (KeyError, OSError, ValueError):
            continue
        season_start = int(data.get("season_start") or 0)
        group = str(data.get("group") or "")
        for row in data.get("rows", []):
            if not isinstance(row, dict) or row.get("playerId") is None:
                continue
            try:
                pid = int(row["playerId"])
            except (TypeError, ValueError):
                continue
            current = by_player.setdefault(
                pid,
                {
                    "player_id": pid,
                    "full_name": None,
                    "birth_date": None,
                    "birth_country": None,
                    "position": None,
                    "height_inches": None,
                    "weight_lbs": None,
                    "shoots_catches": None,
                    "draft_year": None,
                    "draft_round": None,
                    "draft_overall_pick": None,
                    "first_season_id": season_start,
                    "last_season_id": season_start,
                },
            )
            current["first_season_id"] = min(
                int(current["first_season_id"] or season_start), season_start
            )
            current["last_season_id"] = max(
                int(current["last_season_id"] or season_start), season_start
            )
            values = {
                "full_name": _row_name(row),
                "birth_date": row.get("birthDate"),
                "birth_country": row.get("birthCountryCode"),
                "position": row.get("positionCode"),
                "height_inches": row.get("height"),
                "weight_lbs": row.get("weight"),
                "shoots_catches": row.get("shootsCatches"),
                "draft_year": row.get("draftYear"),
                "draft_round": row.get("draftRound"),
                "draft_overall_pick": row.get("draftOverall"),
            }
            for field, value in values.items():
                if current.get(field) in (None, "") and value not in (None, ""):
                    current[field] = value
            if group == "goalie" and current.get("position") is None:
                current["position"] = "G"

    bios = pd.DataFrame(list(by_player.values()), columns=BIOS_COLUMNS)
    if bios.empty:
        return bios, {
            "source_name": manifest.get("source_name"),
            "source_url": manifest.get("source_url"),
            "downloaded_at_utc": manifest.get("downloaded_at_utc"),
            "players": 0,
            "warnings": manifest.get("warnings", []),
        }
    bios["birth_date"] = bios["birth_date"].astype(str).where(
        bios["birth_date"].notna(), None
    )
    bios["birth_year"] = pd.to_numeric(
        bios["birth_date"].str.slice(0, 4), errors="coerce"
    ).astype("Int64")
    for column in ("draft_year", "draft_round", "draft_overall_pick"):
        bios[column] = pd.to_numeric(bios[column], errors="coerce").astype("Int64")
    for column in ("height_inches", "weight_lbs", "first_season_id", "last_season_id"):
        bios[column] = pd.to_numeric(bios[column], errors="coerce").astype("Int64")
    bios = bios.sort_values("player_id").reset_index(drop=True)
    meta = {
        "source_name": manifest.get("source_name"),
        "source_url": manifest.get("source_url"),
        "downloaded_at_utc": manifest.get("downloaded_at_utc"),
        "min_start_year": manifest.get("min_start_year"),
        "max_start_year": manifest.get("max_start_year"),
        "files": len(manifest.get("files", [])),
        "players": int(len(bios)),
        "players_with_birth_date": int(bios["birth_date"].notna().sum()),
        "players_with_draft_pick": int(bios["draft_overall_pick"].notna().sum()),
        "warnings": manifest.get("warnings", []),
    }
    return bios, meta


def download_search_index(
    raw_dir: Path,
    *,
    refresh: bool = False,
    delay: float = 1.0,
    timeout: float = 120.0,
    max_retries: int = 3,
    session=None,
    sleep=time.sleep,
) -> tuple[list[dict], dict]:
    """Cache NHL.com's complete player search index (one request, ~9 MB)."""
    raw_dir = Path(raw_dir)
    raw_path = raw_dir / "search_index.json"
    manifest_path = raw_dir / "search_manifest.json"
    cached = _read_manifest(manifest_path)
    if not refresh and raw_path.is_file() and cached:
        try:
            content = raw_path.read_bytes()
            if (
                len(content) == int(cached.get("bytes", -1))
                and _sha256(content) == cached.get("sha256")
            ):
                rows = json.loads(content)
                if isinstance(rows, list):
                    return rows, cached
        except (OSError, TypeError, ValueError):
            pass
    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        user_agent=SEARCH_USER_AGENT,
        sleep=sleep,
    )
    url = f"{SEARCH_API_URL}?{urlencode({'culture': 'en-us', 'limit': 100000, 'q': '*'})}"
    content, headers = downloader.get(url, expect="json")
    rows = json.loads(content)
    if not isinstance(rows, list):
        raise PayloadError("NHL search index response is not a list")
    _atomic_write(raw_path, content)
    manifest = {
        "source_name": "NHL.com player search index",
        "source_url": SEARCH_API_URL,
        "downloaded_at_utc": _utc_now(),
        "players": len(rows),
        "bytes": len(content),
        "sha256": _sha256(content),
        "content_type": headers.get("content_type") or headers.get("Content-Type"),
    }
    _write_manifest(manifest_path, manifest)
    return rows, manifest


def _landing_manifest(entries: dict[int, dict], unavailable: dict[str, str]) -> dict:
    return {
        "schema_version": PLAYER_SCHEMA_VERSION,
        "source_name": "NHL.com (official NHL API)",
        "source_url": PLAYER_API_TEMPLATE,
        "downloaded_at_utc": _utc_now(),
        "player_ids": sorted(entries),
        "unavailable": unavailable,
        "files": [entries[pid] for pid in sorted(entries)],
    }


def download_player_details_bulk(
    raw_dir: Path,
    player_ids: list[int] | set[int],
    *,
    refresh: bool = False,
    max_workers: int = 4,
    delay: float = 0.25,
    timeout: float = 30.0,
    max_retries: int = 3,
    sleep=time.sleep,
) -> dict:
    """Fetch many NHL player landing JSON files with resumable caching.

    Uses small worker batches so existing cached players are reused and a
    manifest write preserves progress. Landing payloads are validated and
    stored in the same ``data/raw/nhl_players`` cache used by the build.
    """
    raw_dir = Path(raw_dir)
    manifest_path = raw_dir / "manifest.json"
    old = _read_manifest(manifest_path)
    entries_by_id: dict[int, dict] = {}
    for entry in old.get("files", []):
        if not isinstance(entry, dict) or entry.get("player_id") is None:
            continue
        pid = int(entry["player_id"])
        if _valid_cached_entry(entry, raw_dir) is not None:
            entries_by_id[pid] = entry
    unavailable: dict[str, str] = dict(old.get("unavailable", {}))
    if refresh:
        for pid in player_ids:
            unavailable.pop(str(int(pid)), None)
    requested = sorted({int(pid) for pid in player_ids})
    to_fetch = [
        pid
        for pid in requested
        if (refresh or pid not in entries_by_id) and (refresh or str(pid) not in unavailable)
    ]
    if not to_fetch:
        if manifest_path.is_file() and old:
            return old
        return _landing_manifest(entries_by_id, unavailable)

    def fetch_chunk(ids: list[int]) -> list[tuple[int, dict | None, str | None]]:
        session = requests.Session()
        downloader = PoliteDownloader(
            delay=delay,
            timeout=timeout,
            max_retries=max_retries,
            session=session,
            user_agent=PLAYER_USER_AGENT,
            sleep=sleep,
        )
        results: list[tuple[int, dict | None, str | None]] = []
        try:
            for pid in ids:
                try:
                    content, headers = downloader.get(
                        PLAYER_API_TEMPLATE.format(player_id=pid), expect="json"
                    )
                    validate_player_data(content, pid)
                    _atomic_write(raw_dir / "players" / f"{pid}.json", content)
                    results.append(
                        (
                            pid,
                            _entry_for_player(pid, content, headers, _utc_now()),
                            None,
                        )
                    )
                except Exception as exc:  # noqa: BLE001 - record unavailable ids
                    results.append((pid, None, str(exc)))
        finally:
            session.close()
        return results

    chunk_size = 20
    chunks = [to_fetch[i : i + chunk_size] for i in range(0, len(to_fetch), chunk_size)]
    completed = 0
    last_write = 0
    LOGGER.info(
        "Fetching NHL player landings for %d draft candidates (%d workers)",
        len(to_fetch),
        max_workers,
    )
    with ThreadPoolExecutor(max_workers=max(1, int(max_workers))) as pool:
        futures = [pool.submit(fetch_chunk, chunk) for chunk in chunks]
        for future in as_completed(futures):
            for pid, entry, error in future.result():
                completed += 1
                if entry is not None:
                    entries_by_id[pid] = entry
                    unavailable.pop(str(pid), None)
                else:
                    unavailable[str(pid)] = error or "unknown error"
            if completed - last_write >= 200 or completed >= len(to_fetch):
                manifest = _landing_manifest(entries_by_id, unavailable)
                _write_manifest(manifest_path, manifest)
                last_write = completed
                LOGGER.info(
                    "NHL player landing cache progress: %d/%d completed",
                    completed,
                    len(to_fetch),
                )
    manifest = _landing_manifest(entries_by_id, unavailable)
    _write_manifest(manifest_path, manifest)
    LOGGER.info(
        "NHL player details cached: %d files (%d unavailable)",
        len(entries_by_id),
        len(unavailable),
    )
    return manifest


def _candidate_rows_by_name(search_rows: list[dict]) -> dict[str, list[dict]]:
    by_key: dict[str, list[dict]] = {}
    for row in search_rows:
        if not isinstance(row, dict) or row.get("playerId") is None:
            continue
        for key in person_name_keys(row.get("name")):
            by_key.setdefault(key, []).append(row)
    return by_key


def _candidate_rows_by_surname(search_rows: list[dict]) -> dict[str, list[dict]]:
    by_key: dict[str, list[dict]] = {}
    for row in search_rows:
        if not isinstance(row, dict) or row.get("playerId") is None:
            continue
        full_key = normalize_person_name(row.get("name"))
        parts = full_key.split()
        if not parts:
            continue
        by_key.setdefault(parts[-1], []).append(row)
    return by_key


def _is_placeholder_pick(pick) -> bool:
    name = str(pick.get("player_name") or "").strip().upper()
    return not name or name in PLACEHOLDER_PICK_NAMES


def _pick_search_candidates(
    pick,
    by_name: dict[str, list[dict]],
    *,
    strict: bool,
) -> set[int]:
    candidates: dict[int, dict] = {}
    for key in person_name_keys(pick.get("player_name")):
        for row in by_name.get(key, []):
            candidates[int(row["playerId"])] = row
    if not strict:
        return set(candidates)
    out: set[int] = set()
    pick_country = pick.get("country_code")
    pick_group = position_group(pick.get("position_code"))
    pick_height = pick.get("height_inches")
    pick_weight = pick.get("weight_lbs")
    for pid, row in candidates.items():
        if (
            pick_country
            and row.get("birthCountry")
            and str(row["birthCountry"]).upper() != str(pick_country).upper()
        ):
            continue
        row_group = position_group(row.get("positionCode"))
        if pick_group and row_group and pick_group != row_group:
            continue
        if (
            pd.notna(pick_height)
            and row.get("heightInInches") is not None
            and abs(int(pick_height) - int(row["heightInInches"])) > 1
        ):
            continue
        if (
            pd.notna(pick_weight)
            and row.get("weightInPounds") is not None
            and abs(int(pick_weight) - int(row["weightInPounds"])) > 10
        ):
            continue
        out.add(pid)
    return out


def _landing_draft_key_map(details: pd.DataFrame) -> dict[tuple[int, int], list[tuple[int, str]]]:
    mapping: dict[tuple[int, int], list[tuple[int, str]]] = {}
    if details is None or details.empty:
        return mapping
    for row in details.to_dict("records"):
        draft_year = row.get("draft_year")
        overall = row.get("draft_overall_pick")
        birth_date = row.get("birth_date")
        if pd.isna(draft_year) or pd.isna(overall) or not birth_date:
            continue
        key = (int(draft_year), int(overall))
        mapping.setdefault(key, []).append((int(row["player_id"]), str(birth_date)))
    return mapping


def _apply_landing_matches(out: pd.DataFrame, details: pd.DataFrame) -> int:
    by_key = _landing_draft_key_map(details)
    used_ids = {
        int(pid)
        for pid in out["nhl_player_id"].dropna().astype(int).tolist()
    }
    matched = 0
    for index, row in out.iterrows():
        if row.get("birth_date"):
            continue
        key = (int(row["draft_year"]), int(row["overall_pick"]))
        candidates = by_key.get(key, [])
        distinct = {pid for pid, _ in candidates}
        if len(distinct) != 1:
            continue
        pid, birth_date = candidates[0]
        if pid in used_ids:
            continue
        used_ids.add(pid)
        out.at[index, "nhl_player_id"] = pid
        out.at[index, "birth_date"] = birth_date
        out.at[index, "birth_date_source"] = "nhl_search_landing"
        matched += 1
    return matched


def resolve_remaining_draft_birth_dates(
    picks: pd.DataFrame,
    bios_raw_dir: Path,
    players_raw_dir: Path,
    *,
    refresh: bool = False,
    max_workers: int = 4,
    delay: float = 0.25,
    timeout: float = 30.0,
) -> tuple[pd.DataFrame, dict]:
    """Resolve still-missing draft birth dates via NHL search + landing pages.

    Search candidates are fetched from NHL.com's search index, then the NHL
    player landing payload's authoritative ``draftDetails`` must exactly match
    the pick's ``(draft_year, overall_pick)`` before a birth date is attached.
    """
    out = picks.copy().reset_index(drop=True)
    valid_mask = ~out.apply(_is_placeholder_pick, axis=1)
    missing_indices = out.index[out["birth_date"].isna() & valid_mask].tolist()
    report = {
        "remaining_before_search": len(missing_indices),
        "search_candidates_requested": 0,
        "landings_fetched": 0,
        "matched_from_search_landings": 0,
        "remaining_after_search": len(missing_indices),
    }
    if not missing_indices:
        return out, report
    search_rows, _search_meta = download_search_index(
        bios_raw_dir, refresh=refresh, delay=1.0
    )
    by_name = _candidate_rows_by_name(search_rows)
    by_surname = _candidate_rows_by_surname(search_rows)

    def candidate_ids(indices: list[int], strict: bool) -> set[int]:
        ids: set[int] = set()
        for index in indices:
            pick = out.loc[index]
            picked = _pick_search_candidates(pick, by_name, strict=strict)
            if not picked and strict:
                picked = _pick_search_candidates(pick, by_name, strict=False)
            ids.update(picked)
        return ids

    first_ids = candidate_ids(missing_indices, strict=True)
    all_ids = set(first_ids)
    if first_ids:
        manifest = download_player_details_bulk(
            players_raw_dir,
            sorted(first_ids),
            refresh=refresh,
            max_workers=max_workers,
            delay=delay,
            timeout=timeout,
        )
        details, _meta = load_player_details(players_raw_dir, manifest)
        report["matched_from_search_landings"] += _apply_landing_matches(out, details)
    still_missing = out.index[out["birth_date"].isna() & valid_mask].tolist()
    if still_missing:
        broad_ids = candidate_ids(still_missing, strict=False) - all_ids
        all_ids.update(broad_ids)
        if broad_ids:
            manifest = download_player_details_bulk(
                players_raw_dir,
                sorted(broad_ids),
                refresh=False,
                max_workers=max_workers,
                delay=delay,
                timeout=timeout,
            )
            details, _meta = load_player_details(players_raw_dir, manifest)
            report["matched_from_search_landings"] += _apply_landing_matches(out, details)

    # Last resort for nickname/parenthetical/alternate first-name spellings:
    # pull all same-surname candidates and let landing draftDetails verify the
    # exact (draft_year, overall_pick) before using a birth date.
    still_missing = out.index[out["birth_date"].isna() & valid_mask].tolist()
    if still_missing:
        surname_ids: set[int] = set()
        for index in still_missing:
            pick = out.loc[index]
            last_name = pick.get("last_name")
            if not isinstance(last_name, str) or not last_name.strip():
                parts = str(pick.get("player_name") or "").split()
                last_name = parts[-1] if parts else ""
            key = normalize_person_name(last_name)
            for row in by_surname.get(key, []):
                surname_ids.add(int(row["playerId"]))
        surname_ids -= all_ids
        all_ids.update(surname_ids)
        if surname_ids:
            manifest = download_player_details_bulk(
                players_raw_dir,
                sorted(surname_ids),
                refresh=False,
                max_workers=max_workers,
                delay=delay,
                timeout=timeout,
            )
            details, _meta = load_player_details(players_raw_dir, manifest)
            report["matched_from_search_landings"] += _apply_landing_matches(out, details)

    out["birth_date"] = out["birth_date"].astype(object).where(
        out["birth_date"].notna(), None
    )
    out["birth_year"] = pd.to_numeric(
        pd.Series(out["birth_date"]).str.slice(0, 4), errors="coerce"
    ).astype("Int64")
    landing_ids = {
        int(pid)
        for pid in out.loc[
            out["birth_date_source"] == "nhl_search_landing", "nhl_player_id"
        ]
        .dropna()
        .astype(int)
        .tolist()
    }
    report["search_candidates_requested"] = len(all_ids)
    report["landings_fetched"] = len(landing_ids)
    report.update(summarize_birth_coverage(out))
    report["remaining_after_search"] = int(
        (out["birth_date"].isna() & valid_mask).sum()
    )
    report["first_round_missing_after_search"] = report.get(
        "first_round_missing_birth_date", 0
    )
    return out, report


def summarize_birth_coverage(picks: pd.DataFrame) -> dict:
    placeholder_mask = picks["player_name"].map(
        lambda value: str(value or "").strip().upper() in PLACEHOLDER_PICK_NAMES
        | {""}
    )
    real = picks.loc[~placeholder_mask]
    has_birth = real["birth_date"].notna()
    first_round = real.loc[real["round"].astype(int) == 1]
    first_round_birth = first_round["birth_date"].notna()
    all_has_birth = picks["birth_date"].notna()
    return {
        "picks_total": int(len(picks)),
        "draftable_picks": int(len(real)),
        "placeholder_picks": int(placeholder_mask.sum()),
        "picks_with_birth_date": int(has_birth.sum()),
        "picks_missing_birth_date": int((~has_birth).sum()),
        "birth_date_coverage_pct": (
            float(has_birth.mean() * 100) if len(real) else 0.0
        ),
        "sources": picks.loc[all_has_birth, "birth_date_source"]
        .value_counts()
        .to_dict(),
        "first_round_picks": int(len(first_round)),
        "first_round_with_birth_date": int(first_round_birth.sum()),
        "first_round_missing_birth_date": int((~first_round_birth).sum()),
        "first_round_coverage_pct": (
            float(first_round_birth.mean() * 100) if len(first_round) else 0.0
        ),
    }


def enrich_draft_picks_with_bios(
    picks: pd.DataFrame,
    bios: pd.DataFrame,
    players: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Fill draft-pick birth dates from linked players and NHL stats bios.

    ``nhl_player_id`` is an NHL.com player identifier and is independent of the
    MoneyPuck-linked ``player_id`` column. ``birth_date_source`` records where
    each date came from so coverage is auditable.
    """
    out = picks.copy().reset_index(drop=True)
    out["nhl_player_id"] = pd.array(
        [None] * len(out), dtype="Int64"
    )
    out["birth_date"] = [None] * len(out)
    out["birth_year"] = pd.array([None] * len(out), dtype="Int64")
    out["birth_date_source"] = [None] * len(out)

    # 1. Picks already linked to a MoneyPuck/NHL player inherit that bio first.
    if players is not None and len(players):
        birth_by_id = {
            int(row.player_id): row.birth_date
            for row in players.itertuples()
            if getattr(row, "birth_date", None) not in (None, "")
        }
        for index, row in out.iterrows():
            pid = row.get("player_id")
            if pid is None or pd.isna(pid):
                continue
            pid_int = int(pid)
            out.at[index, "nhl_player_id"] = pid_int
            birth_date = birth_by_id.get(pid_int)
            if birth_date:
                out.at[index, "birth_date"] = str(birth_date)
                out.at[index, "birth_date_source"] = "linked_player_bio"

    # 2. Exact draft key match against NHL Stats API bios (all eras, incl. non-MoneyPuck).
    bios_clean = bios.copy()
    bios_clean = bios_clean.loc[
        bios_clean["draft_year"].notna()
        & bios_clean["draft_overall_pick"].notna()
        & bios_clean["birth_date"].notna()
    ]
    bios_by_pick: dict[tuple[int, int], list[dict]] = {}
    for row in bios_clean.to_dict("records"):
        key = (int(row["draft_year"]), int(row["draft_overall_pick"]))
        bios_by_pick.setdefault(key, []).append(row)
    ambiguous_bios: list[dict] = []
    used_nhl_ids: set[int] = set()
    for index, row in out.iterrows():
        if row.get("birth_date"):
            pid = row.get("nhl_player_id")
            if pid is not None and not pd.isna(pid):
                used_nhl_ids.add(int(pid))
            continue
        key = (int(row["draft_year"]), int(row["overall_pick"]))
        candidates = bios_by_pick.get(key, [])
        # Multiple distinct player IDs for one draft key would be a source conflict.
        distinct_ids = {int(c["player_id"]) for c in candidates}
        if len(distinct_ids) != 1:
            if len(distinct_ids) > 1:
                ambiguous_bios.append(
                    {"draft_year": key[0], "overall_pick": key[1], "players": sorted(distinct_ids)}
                )
            continue
        candidate = candidates[0]
        nhl_id = int(candidate["player_id"])
        if nhl_id in used_nhl_ids:
            continue
        used_nhl_ids.add(nhl_id)
        out.at[index, "nhl_player_id"] = nhl_id
        out.at[index, "birth_date"] = str(candidate["birth_date"])
        out.at[index, "birth_date_source"] = "nhl_stats_bios"

    out["birth_date"] = out["birth_date"].astype(object).where(
        out["birth_date"].notna(), None
    )
    out["birth_year"] = pd.to_numeric(
        pd.Series(out["birth_date"]).str.slice(0, 4), errors="coerce"
    ).astype("Int64")
    out["birth_date_source"] = out["birth_date_source"].astype(object).where(
        out["birth_date_source"].notna(), None
    )
    report = summarize_birth_coverage(out)
    report.update(
        {
            "nhl_bios_matched": int(
                (out["birth_date_source"] == "nhl_stats_bios").sum()
            ),
            "nhl_bios_ambiguous_draft_keys": ambiguous_bios[:25],
            "nhl_bios_ambiguous_count": len(ambiguous_bios),
        }
    )
    return out, report
