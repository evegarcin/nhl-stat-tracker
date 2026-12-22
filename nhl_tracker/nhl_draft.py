"""Official NHL draft picks, cached from the NHL.com API and matched to players.

Source: https://api-web.nhle.com/v1/draft/picks/{year}/all (the official API
behind NHL.com). The endpoint exposes draft classes 1979-2026; each JSON file
contains round, pick, team, player name/position/country, and amateur club.
There are no player IDs in this endpoint, so picks are matched to MoneyPuck's
NHL player IDs using name, position, draft age, and (where useful) country.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd

from .clean import normalize_team_code
from .download import DownloadError, PayloadError, PoliteDownloader, _atomic_write, _sha256
from .validation import _utc_now

LOGGER = logging.getLogger(__name__)

DRAFT_SCHEMA_VERSION = 1
DRAFT_API_TEMPLATE = "https://api-web.nhle.com/v1/draft/picks/{year}/all"
DRAFT_USER_AGENT = (
    "nhl-stat-tracker/0.2 (personal, non-commercial research; "
    "polite cached downloader for the official NHL API)"
)
DRAFT_MIN_YEAR = 1979
POSITION_GROUPS = {
    "C": "F",
    "L": "F",
    "R": "F",
    "LW": "F",
    "RW": "F",
    "W": "F",
    "F": "F",
    "D": "D",
    "G": "G",
}
DRAFT_COLUMNS = [
    "draft_year",
    "round",
    "pick_in_round",
    "overall_pick",
    "team_abbrev",
    "team_name",
    "team_pick_history",
    "player_name",
    "first_name",
    "last_name",
    "name_key",
    "position_code",
    "country_code",
    "height_inches",
    "weight_lbs",
    "amateur_league",
    "amateur_club",
]
SUFFIX_RE = re.compile(r"\s+(jr|sr|ii|iii|iv)$")
NICKNAME_GROUPS = [
    {"mike", "michael"},
    {"bill", "william", "will", "billie"},
    {"bob", "bobby", "robert", "rob"},
    {"tony", "anthony"},
    {"drew", "andrew"},
    {"joe", "joey", "joseph"},
    {"tom", "tommy", "thomas"},
    {"jim", "jimmy", "james"},
    {"dave", "davey", "david"},
    {"steve", "stevie", "stephen", "steven"},
    {"rick", "rich", "richie", "richard"},
    {"ted", "teddy", "edward", "ned"},
    {"jake", "jacob"},
    {"nate", "nathan", "nathanael"},
    {"nick", "nicholas", "nikolas"},
    {"pat", "patrick"},
    {"greg", "gregory"},
    {"jeff", "jeffrey", "geoffrey"},
    {"ken", "kenneth"},
    {"ron", "ronald"},
    {"don", "donald"},
    {"doug", "douglas"},
    {"brad", "bradley"},
    {"chris", "christopher"},
    {"matt", "matthew"},
    {"zach", "zachary"},
    {"alex", "alexander"},
    {"dan", "danny", "daniel"},
    {"jon", "jonathan"},
    {"ben", "benjamin"},
    {"sam", "samuel"},
    {"max", "maxime", "maxwell"},
    {"cam", "cameron"},
    {"tim", "timothy"},
]
NICKNAMES: dict[str, set[str]] = defaultdict(set)
for _group in NICKNAME_GROUPS:
    for _name in _group:
        NICKNAMES[_name].update(_group)


class DraftDataError(RuntimeError):
    """NHL draft data failed a structural or mapping check."""


def _draft_url(year: int) -> str:
    return DRAFT_API_TEMPLATE.format(year=year)


def _normalize_plain_name(text: str) -> str:
    text = str(text).casefold()
    text = text.replace("’", "'").replace("`", "'")
    text = text.replace("'", "").replace(".", "").replace(",", "")
    text = re.sub(r"[-–—]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return SUFFIX_RE.sub("", text).strip()


def normalize_person_name(name: str | None) -> str:
    """Case/accent/punctuation-insensitive name key (accents transliterated)."""
    if name is None or (isinstance(name, float) and pd.isna(name)):
        return ""
    decomposed = unicodedata.normalize("NFKD", str(name))
    text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _normalize_plain_name(text)


# Some MoneyPuck names drop an accented letter instead of transliterating it
# (e.g. "Juraj Slafkovsk" for Slafkovský, "Tim Sttzle" for Stützle). A second
# key removes accented characters entirely so both encodings can meet.
_ACCENT_DROP_SPECIAL = set("øØæÆœŒłŁđĐðÐþÞß")


def normalize_person_name_dropped(name: str | None) -> str:
    """Name key with accented/special letters removed rather than transliterated."""
    if name is None or (isinstance(name, float) and pd.isna(name)):
        return ""
    kept = []
    for char in str(name):
        if char in _ACCENT_DROP_SPECIAL:
            continue
        decomposed = unicodedata.normalize("NFKD", char)
        if any(unicodedata.combining(part) for part in decomposed):
            continue
        kept.append(char)
    return _normalize_plain_name("".join(kept))


def person_name_keys(name: str | None) -> set[str]:
    return {k for k in (normalize_person_name(name), normalize_person_name_dropped(name)) if k}


def position_group(position) -> str | None:
    """Collapse forward positions (C/L/R/LW/RW/F) into one matching group."""
    if position is None or (not isinstance(position, str) and pd.isna(position)):
        return None
    parts = [p.strip().upper() for p in str(position).split("/") if p.strip()]
    if not parts:
        return None
    primary = parts[0]
    if primary == "G":
        return "G"
    if primary == "D":
        return "D"
    if primary in {"C", "L", "R", "LW", "RW", "W", "F"}:
        return "F"
    return None


def first_name_equivalent(left: str, right: str) -> bool:
    """Conservative nickname/spelling equivalence for draft-name fallback."""
    if not left or not right:
        return False
    if left == right:
        return True
    if right in NICKNAMES.get(left, set()):
        return True
    shortest = min(len(left), len(right))
    if shortest >= 3 and (left.startswith(right) or right.startswith(left)):
        return True
    ratio = SequenceMatcher(None, left, right).ratio()
    return ratio >= 0.84 and abs(len(left) - len(right)) <= 3 and left[0] == right[0]


def _present(value) -> bool:
    return value is not None and not bool(pd.isna(value))


def _text(value) -> str | None:
    """Pull the English/default string out of an NHL API localized field."""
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


def validate_draft_data(content: bytes, year: int) -> dict:
    """Validate one draft-year JSON response and return the parsed object."""
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PayloadError(f"invalid JSON for draft {year}: {exc}") from exc
    if not isinstance(data, dict):
        raise PayloadError(f"draft {year}: response is not a JSON object")
    if int(data.get("draftYear", -1)) != int(year):
        raise PayloadError(
            f"draft {year}: draftYear is {data.get('draftYear')!r}, expected {year}"
        )
    if not isinstance(data.get("picks"), list):
        raise PayloadError(f"draft {year}: 'picks' is not a list")
    return data


def _draft_entry(
    year: int, content: bytes, *, downloaded_at: str, pick_count: int, state: str | None
) -> dict:
    logical_name = f"draft_picks/{year}.json"
    return {
        "logical_name": logical_name,
        "kind": "draft_picks",
        "year": int(year),
        "url": _draft_url(int(year)),
        "raw_path": logical_name,
        "bytes": len(content),
        "sha256": _sha256(content),
        "pick_count": int(pick_count),
        "state": state,
        "downloaded_at_utc": downloaded_at,
    }


def _draft_manifest_valid(manifest: dict, raw_dir: Path) -> bool:
    try:
        if manifest.get("schema_version") != DRAFT_SCHEMA_VERSION:
            return False
        years = manifest["draft_years"]
        if not years or len(manifest["files"]) != len(years):
            return False
        entries_by_year = {int(e["year"]): e for e in manifest["files"]}
        for year in years:
            entry = entries_by_year[int(year)]
            path = raw_dir / entry["raw_path"]
            if not path.is_file():
                LOGGER.info("Cached draft file missing: %s", path)
                return False
            content = path.read_bytes()
            if len(content) != entry["bytes"] or _sha256(content) != entry["sha256"]:
                LOGGER.info("Cached draft file changed on disk: %s", path)
                return False
            validate_draft_data(content, int(year))
        return True
    except (KeyError, OSError, PayloadError, TypeError, ValueError) as exc:
        LOGGER.info("Cached draft manifest is not usable: %s", exc)
        return False


def _read_draft_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text())
        return manifest if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return None


def download_draft_picks(
    raw_dir: Path,
    *,
    refresh: bool = False,
    delay: float = 2.0,
    timeout: float = 120.0,
    max_retries: int = 4,
    session=None,
    sleep=None,
) -> dict:
    """Ensure every NHL draft class JSON is cached locally; return the manifest.

    Uses a seed year to discover the API's available draft years, then caches
    one small JSON per draft. A valid cache makes zero network requests.
    """
    import time

    sleep = sleep or time.sleep
    raw_dir = Path(raw_dir)
    manifest_path = raw_dir / "manifest.json"
    old_manifest = _read_draft_manifest(manifest_path)

    if not refresh and old_manifest and _draft_manifest_valid(old_manifest, raw_dir):
        LOGGER.info("Using cached NHL draft data in %s (no network requests)", raw_dir)
        return old_manifest

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        user_agent=DRAFT_USER_AGENT,
        sleep=sleep,
    )
    old_by_year = {
        int(entry["year"]): entry
        for entry in (old_manifest or {}).get("files", [])
        if isinstance(entry, dict) and entry.get("year") is not None
    }

    # Seed with the current year (or the latest year already known from cache).
    seed_candidates = []
    if old_manifest and old_manifest.get("draft_years"):
        seed_candidates.append(max(int(y) for y in old_manifest["draft_years"]))
    current_year = datetime.now(timezone.utc).year
    for year in (current_year, current_year - 1, DRAFT_MIN_YEAR):
        if year not in seed_candidates:
            seed_candidates.append(year)

    seed_data = None
    seed_year = None
    seed_content = None
    seed_headers = None
    last_error: Exception | None = None
    for candidate in seed_candidates:
        try:
            LOGGER.info("Fetching NHL draft index year %s", candidate)
            content, headers = downloader.get(_draft_url(candidate), expect="json")
            data = validate_draft_data(content, candidate)
        except (DownloadError, PayloadError) as exc:
            last_error = exc
            LOGGER.info("Draft seed year %s unavailable: %s", candidate, exc)
            continue
        seed_year, seed_content, seed_headers, seed_data = candidate, content, headers, data
        break
    if seed_year is None:
        raise DownloadError(f"Could not fetch an NHL draft seed year: {last_error}")

    draft_years = seed_data.get("draftYears")
    if not isinstance(draft_years, list) or not draft_years:
        draft_years = list(range(DRAFT_MIN_YEAR, seed_year + 1))
    draft_years = sorted({int(y) for y in draft_years})
    if seed_year not in draft_years:
        draft_years.append(seed_year)
        draft_years.sort()

    entries: list[dict] = []
    for year in draft_years:
        path = raw_dir / "draft_picks" / f"{year}.json"
        rel_path = Path("draft_picks") / f"{year}.json"
        previous = old_by_year.get(year)

        fetched_this_run = False
        if year == seed_year:
            content, headers, data = seed_content, seed_headers, seed_data
            fetched_this_run = True
        else:
            data = None
            content = None
            headers = None
            if not refresh and previous and path.is_file():
                try:
                    cached = path.read_bytes()
                    if (
                        len(cached) == previous.get("bytes")
                        and _sha256(cached) == previous.get("sha256")
                    ):
                        data = validate_draft_data(cached, year)
                        content = cached
                        headers = {
                            "content_type": previous.get("content_type"),
                            "last_modified": previous.get("last_modified"),
                        }
                        LOGGER.info("Using cached %s", Path("draft_picks") / f"{year}.json")
                except (OSError, PayloadError):
                    data = None
            if data is None:
                LOGGER.info("Downloading NHL draft picks %s", year)
                content, headers = downloader.get(_draft_url(year), expect="json")
                data = validate_draft_data(content, year)
                fetched_this_run = True

        _atomic_write(path, content)
        downloaded_at = (
            _utc_now()
            if fetched_this_run or not previous
            else previous.get("downloaded_at_utc") or _utc_now()
        )
        entry = _draft_entry(
            year,
            content,
            downloaded_at=downloaded_at,
            pick_count=len(data["picks"]),
            state=data.get("state"),
        )
        entry["raw_path"] = rel_path.as_posix()
        entry["logical_name"] = rel_path.as_posix()
        entry["content_type"] = headers.get("content_type") or headers.get("Content-Type")
        entry["last_modified"] = headers.get("last_modified") or headers.get("Last-Modified")
        entries.append(entry)

    manifest = {
        "schema_version": DRAFT_SCHEMA_VERSION,
        "source_name": "NHL.com (official NHL API)",
        "source_url": "https://api-web.nhle.com/v1/draft/picks/{year}/all",
        "downloaded_at_utc": _utc_now(),
        "draft_years": draft_years,
        "files": entries,
    }
    _atomic_write(
        manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    )
    LOGGER.info("Saved NHL draft manifest to %s (%d draft classes)", manifest_path, len(entries))
    return manifest


def load_draft_picks(raw_dir: Path, manifest: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """Flatten cached draft JSON into one typed row per pick, plus source metadata."""
    raw_dir = Path(raw_dir)
    if manifest is None:
        manifest_path = raw_dir / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(
                f"{manifest_path} not found; run `python -m nhl_tracker build` first"
            )
        manifest = json.loads(manifest_path.read_text())

    entries_by_year = {int(e["year"]): e for e in manifest["files"]}
    records: list[dict] = []
    states: dict[int, str | None] = {}
    for year in sorted(int(y) for y in manifest["draft_years"]):
        entry = entries_by_year[year]
        path = raw_dir / entry["raw_path"]
        data = validate_draft_data(path.read_bytes(), year)
        states[year] = data.get("state")
        for pick in data["picks"]:
            first = _text(pick.get("firstName"))
            last = _text(pick.get("lastName"))
            player_name = " ".join(part for part in (first, last) if part) or None
            try:
                overall_pick = int(pick["overallPick"])
                pick_round = int(pick["round"])
                pick_in_round = int(pick["pickInRound"])
            except (KeyError, TypeError, ValueError) as exc:
                raise DraftDataError(
                    f"draft {year}: malformed pick numbers in {pick!r}"
                ) from exc
            team_abbrev = (
                _text(pick.get("teamAbbrev"))
                or _text(pick.get("displayAbbrev"))
                or _text(pick.get("teamPickHistory"))
            )
            if team_abbrev:
                team_abbrev = normalize_team_code(team_abbrev)
            records.append(
                {
                    "draft_year": year,
                    "round": pick_round,
                    "pick_in_round": pick_in_round,
                    "overall_pick": overall_pick,
                    "team_abbrev": team_abbrev,
                    "team_name": _text(pick.get("teamName")),
                    "team_pick_history": _text(pick.get("teamPickHistory")),
                    "player_name": player_name,
                    "first_name": first,
                    "last_name": last,
                    "name_key": normalize_person_name(player_name),
                    "position_code": (_text(pick.get("positionCode")) or "").upper() or None,
                    "country_code": (_text(pick.get("countryCode")) or "").upper() or None,
                    "height_inches": pick.get("height"),
                    "weight_lbs": pick.get("weight"),
                    "amateur_league": _text(pick.get("amateurLeague")),
                    "amateur_club": _text(pick.get("amateurClubName")),
                }
            )

    picks = pd.DataFrame(records, columns=DRAFT_COLUMNS)
    if picks.empty:
        raise DraftDataError("No draft picks loaded")
    for column in ("height_inches", "weight_lbs"):
        picks[column] = pd.to_numeric(picks[column], errors="coerce").astype("Int64")
    for column in ("round", "pick_in_round", "overall_pick", "draft_year"):
        picks[column] = picks[column].astype("int64")
    if picks.duplicated(["draft_year", "overall_pick"]).any():
        examples = picks.loc[
            picks.duplicated(["draft_year", "overall_pick"], keep=False),
            ["draft_year", "overall_pick", "player_name"],
        ].head(5)
        raise DraftDataError(f"Draft pick keys are not unique: {examples.to_dict('records')}")
    if picks["name_key"].eq("").any():
        blank = picks.loc[picks["name_key"].eq(""), ["draft_year", "overall_pick"]]
        LOGGER.warning(
            "%d draft picks have no player name; they will remain unmatched: %s",
            len(blank),
            blank.head(5).to_dict("records"),
        )

    picks = picks.sort_values(["draft_year", "overall_pick"]).reset_index(drop=True)
    meta = {
        "source_name": "NHL.com (official NHL API)",
        "source_url": "https://api-web.nhle.com/v1/draft/picks/{year}/all",
        "downloaded_at_utc": manifest.get("downloaded_at_utc"),
        "first_draft_year": int(picks["draft_year"].min()),
        "last_draft_year": int(picks["draft_year"].max()),
        "draft_years": sorted(int(y) for y in manifest["draft_years"]),
        "picks": int(len(picks)),
        "picks_without_name": int((picks["name_key"] == "").sum()),
        "states": {str(k): v for k, v in states.items()},
    }
    return picks, meta


def _exact_edge_score(player: dict, pick: dict) -> float | None:
    """Score a player-to-pick edge for full-name matches; None if implausible."""
    if player["pos_group"] is None or pick["pos_group"] is None:
        return None
    # Position changes after the draft are real (e.g. Brent Burns RW -> D) but
    # rare enough that we require a same-name, same-position match first and
    # let NHL player-landing data verify only the exceptional unmatched cases.
    if player["pos_group"] != pick["pos_group"]:
        return None
    if _present(player["birth_year"]):
        age = int(pick["draft_year"]) - int(player["birth_year"])
        if age < 17 or age > 32:
            return None
        age_score = abs(age - 18) * 2.0
    else:
        age_score = 4.0
    if (
        player["country"] is not None
        and pick["country_code"] is not None
        and player["country"] == pick["country_code"]
    ):
        country_score = 0.0
    elif player["country"] is None or pick["country_code"] is None:
        country_score = 1.0
    else:
        country_score = 3.0
    if (
        _present(player["height_inches"])
        and _present(player["weight_lbs"])
        and _present(pick["height_inches"])
        and _present(pick["weight_lbs"])
    ):
        size_score = (
            abs(int(player["height_inches"]) - int(pick["height_inches"])) * 0.15
            + abs(int(player["weight_lbs"]) - int(pick["weight_lbs"])) * 0.04
        )
    else:
        size_score = 1.0
    return age_score + country_score + size_score


def _same_person_key(name_key: str, last_key: str) -> bool:
    return bool(name_key and last_key) and (
        name_key == last_key or name_key.endswith(" " + last_key)
    )


def _first_of_full_name(name_key: str, last_key: str) -> str:
    if name_key == last_key:
        return ""
    return name_key[: -(len(last_key) + 1)].strip()


def _pick_matches_player_name(player_keys: set[str], pick: dict) -> bool:
    """Nickname/accent-tolerant name comparison for the fallback pass."""
    for player_key in player_keys:
        for last_key in pick["last_keys"]:
            if _same_person_key(player_key, last_key):
                player_first = _first_of_full_name(player_key, last_key)
                if any(
                    first_name_equivalent(player_first, first_key)
                    for first_key in pick["first_keys"]
                ):
                    return True
    return False


def _name_suffixes(keys: set[str]) -> set[str]:
    suffixes: set[str] = set()
    for key in keys:
        tokens = key.split()
        for start in range(len(tokens)):
            suffixes.add(" ".join(tokens[start:]))
    return suffixes


def _consonant_skeleton(text: str) -> str:
    """Rough surname skeleton for transliteration/dropped-vowel variants."""
    letters = "".join(ch for ch in text if ch.isalpha())
    return re.sub(r"[aeiouy]", "", letters)


def match_draft_picks(
    players: pd.DataFrame,
    picks: pd.DataFrame,
    details: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Attach MoneyPuck ``player_id`` values to NHL draft picks.

    ``details`` is the optional NHL player-detail table. For players in that
    table the NHL's own ``draftDetails`` are authoritative (including undrafted
    status). Everyone else is matched with a conservative name + position +
    draft-age scorer. Unmatched players who still have a same-name pick
    candidate are returned in ``needs_review_ids`` so the build can verify them
    with one player-landing request instead of guessing.
    """
    picks_out = picks.copy().reset_index(drop=True)
    picks_out["first_keys"] = picks_out["first_name"].map(person_name_keys)
    picks_out["last_keys"] = picks_out["last_name"].map(person_name_keys)
    picks_out["name_keys"] = picks_out["player_name"].map(person_name_keys)
    picks_out["pos_group"] = picks_out["position_code"].map(position_group)
    pick_records = picks_out[
        [
            "draft_year",
            "overall_pick",
            "name_keys",
            "first_keys",
            "last_keys",
            "pos_group",
            "country_code",
            "height_inches",
            "weight_lbs",
        ]
    ].to_dict("records")

    player_records: list[dict] = []
    for row in players.itertuples(index=False):
        position = getattr(row, "position", None)
        birth_year = getattr(row, "birth_year", None)
        player_records.append(
            {
                "player_id": int(row.player_id),
                "player_name": row.player_name,
                "name_keys": person_name_keys(row.player_name),
                "pos_group": position_group(position),
                "position": position,
                "birth_year": birth_year if _present(birth_year) else None,
                "country": getattr(row, "nationality", None)
                if _present(getattr(row, "nationality", None))
                else None,
                "height_inches": getattr(row, "height_inches", None),
                "weight_lbs": getattr(row, "weight_lbs", None),
            }
        )
    all_player_ids = {p["player_id"] for p in player_records}

    assigned_picks: dict[int, tuple[int, str]] = {}
    pick_lookup = {
        (int(rec["draft_year"]), int(rec["overall_pick"])): idx
        for idx, rec in enumerate(pick_records)
    }
    detail_ids: set[int] = set()
    verified_undrafted = 0
    api_missing_pick: list[dict] = []

    if details is not None and not details.empty:
        for det in details.itertuples(index=False):
            pid = int(det.player_id)
            if pid not in all_player_ids:
                continue
            detail_ids.add(pid)
            if _present(det.draft_year) and _present(det.draft_overall_pick):
                key = (int(det.draft_year), int(det.draft_overall_pick))
                pick_idx = pick_lookup.get(key)
                if pick_idx is None:
                    api_missing_pick.append({"player_id": pid, "pick": key})
                elif pick_idx in assigned_picks:
                    raise DraftDataError(
                        f"NHL API maps two players to draft pick {key}: "
                        f"{assigned_picks[pick_idx][0]} and {pid}"
                    )
                else:
                    assigned_picks[pick_idx] = (pid, "nhl_api_player")
            else:
                verified_undrafted += 1

    remaining = [p for p in player_records if p["player_id"] not in detail_ids]
    picks_by_key: dict[str, list[int]] = defaultdict(list)
    picks_by_last_key: dict[str, list[int]] = defaultdict(list)
    picks_by_last_skeleton: dict[str, list[int]] = defaultdict(list)
    for idx, rec in enumerate(pick_records):
        for key in rec["name_keys"]:
            picks_by_key[key].append(idx)
        for key in rec["last_keys"]:
            picks_by_last_key[key].append(idx)
            picks_by_last_skeleton[_consonant_skeleton(key)].append(idx)

    # Pass 1: full-name matches (including dropped-accent encodings), scored by
    # draft-age plausibility, position, country, and size; greedy assignment.
    edges: list[tuple[float, int, int]] = []  # (score, player_id, pick_idx)
    for p in remaining:
        candidate_indices: set[int] = set()
        for key in p["name_keys"]:
            candidate_indices.update(picks_by_key.get(key, ()))
        for pick_idx in candidate_indices:
            if pick_idx in assigned_picks:
                continue
            score = _exact_edge_score(p, pick_records[pick_idx])
            if score is not None:
                edges.append((score, p["player_id"], pick_idx))
    edges.sort(key=lambda edge: (edge[0], edge[1], edge[2]))
    used_players: set[int] = set()
    for _, player_id, pick_idx in edges:
        if player_id in used_players or pick_idx in assigned_picks:
            continue
        assigned_picks[pick_idx] = (player_id, "name_exact")
        used_players.add(player_id)
    assigned_player_ids = {pid for pid, _ in assigned_picks.values()}

    # Pass 2: conservative nickname/spelling fallback (e.g. Mitch/Mitchell,
    # Mathew/Matthew, Zach/Zachary), only when exactly one pick is plausible.
    ambiguous_variant_players: dict[int, list[dict]] = {}
    for p in remaining:
        if p["player_id"] in assigned_player_ids:
            continue
        if p["birth_year"] is None or p["pos_group"] is None:
            continue
        candidates: list[int] = []
        candidate_indices: set[int] = set()
        for suffix in _name_suffixes(p["name_keys"]):
            candidate_indices.update(picks_by_last_key.get(suffix, ()))
        for idx in sorted(candidate_indices):
            rec = pick_records[idx]
            if idx in assigned_picks:
                continue
            if rec["pos_group"] != p["pos_group"]:
                continue
            age = int(rec["draft_year"]) - int(p["birth_year"])
            if age < 17 or age > 22:
                continue
            if (
                p["country"] is not None
                and rec["country_code"] is not None
                and p["country"] != rec["country_code"]
            ):
                continue
            if not _pick_matches_player_name(p["name_keys"], rec):
                continue
            candidates.append(idx)
        if len(candidates) == 1:
            pick_idx = candidates[0]
            assigned_picks[pick_idx] = (p["player_id"], "name_variant")
            assigned_player_ids.add(p["player_id"])
        elif len(candidates) > 1:
            ambiguous_variant_players[p["player_id"]] = [
                {
                    "draft_year": int(pick_records[i]["draft_year"]),
                    "overall_pick": int(pick_records[i]["overall_pick"]),
                    "player_name": picks_out.iloc[i]["player_name"],
                }
                for i in candidates
            ]

    # Pass 3: transliteration/dropped-vowel surnames when the API itself has
    # already ASCII-folded a letter that MoneyPuck dropped (Jesse Ylnen vs
    # Jesse Ylonen, Anton Silaev vs Anton Silayev). Same position/age/country
    # and an equivalent first name must hold, and only a unique pick is used.
    for p in remaining:
        if p["player_id"] in assigned_player_ids:
            continue
        if p["birth_year"] is None or p["pos_group"] is None:
            continue
        candidate_indices: set[int] = set()
        for key in p["name_keys"]:
            tokens = key.split()
            for start in range(1, len(tokens)):
                suffix = " ".join(tokens[start:])
                candidate_indices.update(
                    picks_by_last_skeleton.get(_consonant_skeleton(suffix), ())
                )
        candidates: list[int] = []
        for idx in sorted(candidate_indices):
            rec = pick_records[idx]
            if idx in assigned_picks:
                continue
            if rec["pos_group"] != p["pos_group"]:
                continue
            age = int(rec["draft_year"]) - int(p["birth_year"])
            if age < 17 or age > 22:
                continue
            if (
                p["country"] is not None
                and rec["country_code"] is not None
                and p["country"] != rec["country_code"]
            ):
                continue
            name_match = False
            for key in p["name_keys"]:
                tokens = key.split()
                for start in range(1, len(tokens)):
                    suffix = " ".join(tokens[start:])
                    if _consonant_skeleton(suffix) not in {
                        _consonant_skeleton(last_key) for last_key in rec["last_keys"]
                    }:
                        continue
                    player_first = " ".join(tokens[:start])
                    if any(
                        first_name_equivalent(player_first, first_key)
                        for first_key in rec["first_keys"]
                    ):
                        name_match = True
                        break
                if name_match:
                    break
            if name_match:
                candidates.append(idx)
        if len(candidates) == 1:
            pick_idx = candidates[0]
            assigned_picks[pick_idx] = (p["player_id"], "name_spelling")
            assigned_player_ids.add(p["player_id"])
        elif len(candidates) > 1:
            ambiguous_variant_players[p["player_id"]] = [
                {
                    "draft_year": int(pick_records[i]["draft_year"]),
                    "overall_pick": int(pick_records[i]["overall_pick"]),
                    "player_name": picks_out.iloc[i]["player_name"],
                }
                for i in candidates
            ]

    # Anyone left with a same-name pick (or ambiguous variant) gets verified by
    # the NHL player endpoint on the next build round; do not guess.
    needs_review_ids: list[int] = []
    needs_review_examples: list[dict] = []
    for p in remaining:
        if p["player_id"] in assigned_player_ids:
            continue
        same_name_picks = sorted(
            {
                idx
                for key in p["name_keys"]
                for idx in picks_by_key.get(key, [])
            }
        )
        reasons = []
        if same_name_picks:
            reasons.append("same-name pick did not pass position/age/ambiguity filters")
        if p["player_id"] in ambiguous_variant_players:
            reasons.append("multiple nickname-fallback candidates")
        if not reasons:
            continue
        needs_review_ids.append(p["player_id"])
        if len(needs_review_examples) < 25:
            example = {
                "player_id": p["player_id"],
                "player_name": p["player_name"],
                "position": p["position"],
                "birth_year": int(p["birth_year"]) if p["birth_year"] else None,
                "country": p["country"],
                "reason": "; ".join(reasons),
                "candidate_picks": [
                    {
                        "draft_year": int(pick_records[i]["draft_year"]),
                        "overall_pick": int(pick_records[i]["overall_pick"]),
                        "name": picks_out.iloc[i]["player_name"],
                        "position_code": picks_out.iloc[i]["position_code"],
                        "country_code": picks_out.iloc[i]["country_code"],
                    }
                    for i in same_name_picks
                ][:4]
                or ambiguous_variant_players.get(p["player_id"], []),
            }
            needs_review_examples.append(example)

    matched_player_ids = [pid for pid, _ in assigned_picks.values()]
    if len(set(matched_player_ids)) != len(matched_player_ids):
        raise DraftDataError("A player was matched to more than one draft pick")
    if any(pid not in all_player_ids for pid in matched_player_ids):
        raise DraftDataError("Draft matching produced an unknown player_id")

    picks_out["player_id"] = pd.array(
        [assigned_picks.get(i, (None, None))[0] for i in range(len(picks_out))],
        dtype="Int64",
    )
    picks_out["match_method"] = [
        assigned_picks.get(i, (None, None))[1] for i in range(len(picks_out))
    ]
    picks_out = picks_out[DRAFT_COLUMNS + ["player_id", "match_method"]].reset_index(drop=True)

    methods = (
        picks_out["match_method"].value_counts().to_dict() if len(picks_out) else {}
    )
    report = {
        "players_total": len(player_records),
        "players_matched_to_pick": len(matched_player_ids),
        "players_not_matched": len(player_records) - len(matched_player_ids),
        "matches_by_method": {str(k): int(v) for k, v in methods.items()},
        "enriched_players_checked": len(detail_ids),
        "verified_undrafted_players": int(verified_undrafted),
        "picks_total": int(len(picks_out)),
        "picks_matched": int(len(assigned_picks)),
        "picks_unmatched": int(len(picks_out) - len(assigned_picks)),
        "api_missing_pick": api_missing_pick,
        "needs_review_ids": sorted(needs_review_ids),
        "needs_review_examples": needs_review_examples,
    }
    return picks_out, report
