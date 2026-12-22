"""NCAA Division I men's hockey skater season stats (College Hockey News archive).

College Hockey News publishes the complete D-I scoring table for each season
(roughly 1,350-1,550 skaters), including seasons back to 2005-06. NCAA.com only
exposes recent seasons and a top-50 page, and stats.ncaa.org blocks automated
requests, so this archive is used as the reproducible NCAA stats source.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

from .download import DownloadError, PayloadError, PoliteDownloader, _atomic_write, _sha256
from .nhl_draft import person_name_keys

LOGGER = logging.getLogger(__name__)

NCAA_SCHEMA_VERSION = 1
NCAA_BASE_URL = "https://www.collegehockeynews.com/stats/overall.php?season={season_id}"
NCAA_SOURCE_NAME = "College Hockey News NCAA D-I men's hockey stats archive"
NCAA_USER_AGENT = (
    "nhl-stat-tracker/0.4 (personal, non-commercial research; "
    "polite cached downloader for NCAA hockey stats pages)"
)
# Seasons are identified by their ending calendar year: 2006 = 2005-06.
NCAA_END_YEARS = tuple(range(2006, 2027))
CLASS_CODES = {
    "fr": 1,
    "freshman": 1,
    "so": 2,
    "sophomore": 2,
    "jr": 3,
    "junior": 3,
    "sr": 4,
    "senior": 4,
    "gr": 5,
    "grad": 5,
    "graduate": 5,
}
REQUIRED_HEADERS = {"Name", "Team", "Pos", "Yr", "GP", "G", "A", "PTS", "PtPG"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _page_url(end_year: int) -> str:
    return NCAA_BASE_URL.format(season_id=f"{end_year - 1}{end_year}")


def _season_label(end_year: int) -> str:
    return f"{end_year - 1}-{str(end_year)[-2:]}"


def _clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value).replace("\xa0", " ")).strip()


def validate_ncaa_page(content: bytes, end_year: int) -> BeautifulSoup:
    if not content:
        raise PayloadError(f"NCAA {end_year}: empty response")
    head = content[:2048].lstrip().lower()
    if head.startswith(b"<!doctype") is False and b"<html" not in head:
        raise PayloadError(f"NCAA {end_year}: response is not HTML")
    soup = BeautifulSoup(content.decode("utf-8", errors="replace"), "html.parser")
    title = _clean_text(soup.title.get_text()) if soup.title else ""
    if "NCAA Statistics" not in title:
        raise PayloadError(f"NCAA {end_year}: unexpected page title {title!r}")
    table = soup.find("table")
    if table is None or not table.find("tr"):
        raise PayloadError(f"NCAA {end_year}: no stats table found")
    return soup


def parse_ncaa_page(html: str, end_year: int) -> pd.DataFrame:
    """Parse one College Hockey News season scoring table into a DataFrame."""
    soup = validate_ncaa_page(html.encode("utf-8"), end_year)
    table = soup.find("table")
    rows = table.find_all("tr")
    header_index = None
    headers: list[str] = []
    for i, row in enumerate(rows):
        cells = [_clean_text(c.get_text(" ")) for c in row.find_all(["th", "td"])]
        if "Name" in cells and "Team" in cells and "GP" in cells:
            header_index = i
            headers = cells
            break
    if header_index is None:
        raise PayloadError(f"NCAA {end_year}: could not find header row")
    missing = REQUIRED_HEADERS - set(headers)
    if missing:
        raise PayloadError(f"NCAA {end_year}: missing columns {sorted(missing)}")

    records = []
    for row in rows[header_index + 1 :]:
        cells = [_clean_text(c.get_text(" ")) for c in row.find_all("td")]
        if len(cells) < len(headers):
            continue
        values = dict(zip(headers, cells[: len(headers)]))
        raw_name = values.get("Name", "")
        if not raw_name or raw_name.lower() == "name":
            continue
        records.append(
            {
                "season_end": int(end_year),
                "season_label": _season_label(end_year),
                "rank": pd.to_numeric(values.get("Rk"), errors="coerce"),
                "player_name": raw_name,
                "team": values.get("Team"),
                "position": values.get("Pos"),
                "class_year": values.get("Yr"),
                "class_code": CLASS_CODES.get(str(values.get("Yr", "")).strip().lower()),
                "gp": pd.to_numeric(values.get("GP"), errors="coerce"),
                "goals": pd.to_numeric(values.get("G"), errors="coerce"),
                "assists": pd.to_numeric(values.get("A"), errors="coerce"),
                "points": pd.to_numeric(values.get("PTS"), errors="coerce"),
                "points_per_game": pd.to_numeric(values.get("PtPG"), errors="coerce"),
                "pim": pd.to_numeric(values.get("PIM"), errors="coerce"),
                "shots": pd.to_numeric(values.get("Shots"), errors="coerce"),
                "shooting_pct": pd.to_numeric(values.get("Sh%"), errors="coerce"),
                "gwg": pd.to_numeric(values.get("GWG"), errors="coerce"),
                "pp_goals": pd.to_numeric(values.get("PPG"), errors="coerce"),
                "sh_goals": pd.to_numeric(values.get("SHG"), errors="coerce"),
                "plus_minus": pd.to_numeric(values.get("+/-"), errors="coerce"),
                "fo_pct": pd.to_numeric(values.get("FO%"), errors="coerce"),
                "toi_per_game": values.get("TOI/G"),
                "source_url": _page_url(end_year),
            }
        )
    frame = pd.DataFrame(records)
    if frame.empty:
        raise PayloadError(f"NCAA {end_year}: no player rows parsed")
    frame["name_keys"] = frame["player_name"].map(person_name_keys)
    frame["name_key"] = frame["player_name"].map(
        lambda x: next(iter(person_name_keys(x)), "")
    )
    return frame


def _read_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text())
        return manifest if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return None


def _manifest_valid(manifest: dict, raw_dir: Path, end_years: list[int]) -> bool:
    try:
        if manifest.get("schema_version") != NCAA_SCHEMA_VERSION:
            return False
        entries = {int(e["season_end"]): e for e in manifest.get("files", [])}
        for year in end_years:
            entry = entries.get(int(year))
            if entry is None:
                return False
            path = raw_dir / entry["raw_path"]
            if not path.is_file():
                return False
            content = path.read_bytes()
            if len(content) != entry.get("bytes") or _sha256(content) != entry.get("sha256"):
                return False
            validate_ncaa_page(content, int(year))
        return True
    except (KeyError, OSError, PayloadError, TypeError, ValueError):
        return False


def _fetch_page(downloader: PoliteDownloader, end_year: int) -> tuple[bytes, dict[str, str]]:
    url = _page_url(end_year)
    last_error = None
    for attempt in range(downloader.max_retries + 1):
        try:
            content, headers = downloader.get(url, expect="html")
            validate_ncaa_page(content, end_year)
            return content, headers
        except (DownloadError, PayloadError) as exc:
            last_error = exc
            if attempt < downloader.max_retries:
                wait = min(60.0, downloader.backoff * (2**attempt))
                LOGGER.info("Retrying NCAA %s in %.1fs: %s", end_year, wait, exc)
                downloader._sleep(wait)
    raise DownloadError(f"Could not fetch NCAA stats for {end_year}: {last_error}")


def download_ncaa_stats(
    raw_dir: Path,
    *,
    end_years: list[int] | tuple[int, ...] = NCAA_END_YEARS,
    refresh: bool = False,
    delay: float = 1.5,
    timeout: float = 60.0,
    max_retries: int = 4,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Cache College Hockey News NCAA overall scoring pages."""
    raw_dir = Path(raw_dir)
    years = sorted(int(y) for y in end_years)
    manifest_path = raw_dir / "manifest.json"
    old = _read_manifest(manifest_path)
    if not refresh and old and _manifest_valid(old, raw_dir, years):
        LOGGER.info("Using cached NCAA stats in %s (no network requests)", raw_dir)
        return old

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        user_agent=NCAA_USER_AGENT,
        sleep=sleep,
    )
    old_entries = {
        int(e["season_end"]): e for e in (old or {}).get("files", []) if "season_end" in e
    }
    entries: list[dict] = []
    for end_year in years:
        path = raw_dir / f"overall_{end_year}.html"
        rel_path = f"overall_{end_year}.html"
        previous = old_entries.get(end_year)
        content = None
        headers = {}
        if not refresh and previous and path.is_file():
            try:
                cached = path.read_bytes()
                validate_ncaa_page(cached, end_year)
                if len(cached) == previous.get("bytes") and _sha256(cached) == previous.get("sha256"):
                    content = cached
                    headers = {
                        "content_type": previous.get("content_type"),
                        "last_modified": previous.get("last_modified"),
                    }
                    LOGGER.info("Using cached NCAA %s (%s)", end_year, _season_label(end_year))
            except (OSError, PayloadError):
                content = None
        if content is None:
            LOGGER.info("Downloading NCAA D-I stats %s", _season_label(end_year))
            content, headers = _fetch_page(downloader, end_year)
            _atomic_write(path, content)
        entries.append(
            {
                "logical_name": rel_path,
                "season_end": end_year,
                "season_label": _season_label(end_year),
                "url": _page_url(end_year),
                "raw_path": rel_path,
                "bytes": len(content),
                "sha256": _sha256(content),
                "content_type": headers.get("content_type") or headers.get("Content-Type"),
                "last_modified": headers.get("last_modified") or headers.get("Last-Modified"),
                "downloaded_at_utc": _now(),
            }
        )

    manifest = {
        "schema_version": NCAA_SCHEMA_VERSION,
        "source_name": NCAA_SOURCE_NAME,
        "source_url": "https://www.collegehockeynews.com/stats/overall.php?season={YYYY1}{YYYY2}",
        "downloaded_at_utc": _now(),
        "season_end_years": years,
        "files": entries,
    }
    _atomic_write(manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    LOGGER.info("Saved NCAA stats manifest to %s (%d seasons)", manifest_path, len(entries))
    return manifest


def load_ncaa_stats(raw_dir: Path, manifest: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """Load and clean all cached NCAA season pages."""
    raw_dir = Path(raw_dir)
    if manifest is None:
        manifest_path = raw_dir / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"{manifest_path} not found; run `python -m nhl_tracker model` first")
        manifest = json.loads(manifest_path.read_text())
    frames = []
    for entry in manifest["files"]:
        path = raw_dir / entry["raw_path"]
        end_year = int(entry["season_end"])
        frames.append(parse_ncaa_page(path.read_text(errors="replace"), end_year))
    frame = pd.concat(frames, ignore_index=True)
    # Sanity checks: one row per player/team/season (transfers can create two rows).
    frame = frame.drop_duplicates(["season_end", "player_name", "team"]).reset_index(drop=True)
    league = (
        frame.loc[frame["gp"] >= 10]
        .groupby("season_end")["points_per_game"]
        .mean()
        .rename("league_ppg")
    )
    frame = frame.merge(league, left_on="season_end", right_index=True, how="left")
    frame["ppg_rel"] = frame["points_per_game"] / frame["league_ppg"]
    frame["season_label"] = frame["season_end"].map(_season_label)
    frame["class_code"] = pd.to_numeric(frame["class_code"], errors="coerce").astype("Int64")
    frame = frame.sort_values(["season_end", "team", "player_name"]).reset_index(drop=True)
    meta = {
        "source_name": manifest.get("source_name", NCAA_SOURCE_NAME),
        "source_url": manifest.get("source_url"),
        "downloaded_at_utc": manifest.get("downloaded_at_utc"),
        "seasons": [int(y) for y in manifest["season_end_years"]],
        "rows": int(len(frame)),
        "players": int(frame["name_key"].nunique()),
        "league_ppg": {str(int(k)): float(v) for k, v in league.items()},
    }
    return frame, meta


SCHOOL_ALIASES = {
    "michigan": "michigan",
    "univ of michigan": "michigan",
    "university of michigan": "michigan",
    "michigan st": "michigan state",
    "michigan state": "michigan state",
    "michigan state u": "michigan state",
    "michigan state university": "michigan state",
    "wisconsin": "wisconsin",
    "u of wisconsin": "wisconsin",
    "univ of wisconsin": "wisconsin",
    "university of wisconsin": "wisconsin",
    "boston university": "boston university",
    "boston u": "boston university",
    "boston college": "boston college",
    "mass lowell": "massachusetts lowell",
    "u mass lowell": "massachusetts lowell",
    "umass lowell": "massachusetts lowell",
    "massachusetts lowell": "massachusetts lowell",
    "umass": "massachusetts",
    "u mass": "massachusetts",
    "massachusetts": "massachusetts",
    "university of massachusetts": "massachusetts",
    "minnesota": "minnesota",
    "u of minnesota": "minnesota",
    "univ of minnesota": "minnesota",
    "university of minnesota": "minnesota",
    "minnesota state": "minnesota state",
    "minnesota state u": "minnesota state",
    "minnesota st": "minnesota state",
    "minnesota duluth": "minnesota duluth",
    "st cloud state": "st cloud state",
    "st cloud state u": "st cloud state",
    "north dakota": "north dakota",
    "u of north dakota": "north dakota",
    "univ of north dakota": "north dakota",
    "university of north dakota": "north dakota",
    "denver": "denver",
    "u of denver": "denver",
    "univ of denver": "denver",
    "university of denver": "denver",
    "notre dame": "notre dame",
    "u of notre dame": "notre dame",
    "university of notre dame": "notre dame",
    "miami": "miami",
    "miami university": "miami",
    "miami ohio": "miami",
    "omaha": "omaha",
    "nebraska omaha": "omaha",
    "providence": "providence",
    "providence college": "providence",
    "northeastern": "northeastern",
    "northeastern u": "northeastern",
    "rpi": "rpi",
    "r p i": "rpi",
    "rensselaer": "rpi",
    "rensselaer polytechnic institute": "rpi",
    "clarkson": "clarkson",
    "clarkson u": "clarkson",
    "st lawrence": "st lawrence",
    "st lawrence u": "st lawrence",
    "ferris state": "ferris state",
    "ferris state u": "ferris state",
    "lake superior": "lake superior state",
    "lake superior state": "lake superior state",
    "lake superior state u": "lake superior state",
    "bowling green": "bowling green",
    "bowling green state u": "bowling green",
    "new hampshire": "new hampshire",
    "u of new hampshire": "new hampshire",
    "university of new hampshire": "new hampshire",
    "maine": "maine",
    "u of maine": "maine",
    "ohio state": "ohio state",
    "ohio state u": "ohio state",
    "penn state": "penn state",
    "arizona state": "arizona state",
    "arizona state u": "arizona state",
    "bemidji state": "bemidji state",
    "bemidji state u": "bemidji state",
    "army": "army",
    "army west point": "army",
    "air force": "air force",
    "holy cross": "holy cross",
    "merrimack": "merrimack",
    "vermont": "vermont",
    "u of vermont": "vermont",
    "dartmouth": "dartmouth",
    "dartmouth college": "dartmouth",
    "harvard": "harvard",
    "harvard u": "harvard",
    "yale": "yale",
    "yale u": "yale",
    "cornell": "cornell",
    "cornell u": "cornell",
    "colgate": "colgate",
    "colgate u": "colgate",
    "brown": "brown",
    "brown u": "brown",
    "princeton": "princeton",
    "princeton u": "princeton",
    "quinnipiac": "quinnipiac",
    "union": "union",
    "union college": "union",
    "sacred heart": "sacred heart",
    "robert morris": "robert morris",
    "rit": "rit",
    "canisius": "canisius",
    "niagara": "niagara",
    "bentley": "bentley",
    "american international": "american international",
    "mercyhurst": "mercyhurst",
    "alaska": "alaska",
    "alaska anchorage": "alaska anchorage",
    "alaska fairbanks": "alaska",
    "western michigan": "western michigan",
    "colorado college": "colorado college",
    "st thomas": "st thomas",
    "augustana": "augustana",
    "lindenwood": "lindenwood",
    "long island": "long island",
    "stonehill": "stonehill",
}


def normalize_school_name(value) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", str(value).lower().replace("&", " and "))
    text = re.sub(r"\s+", " ", text).strip()
    if text in SCHOOL_ALIASES:
        return SCHOOL_ALIASES[text]
    # Try stripping common suffixes and prefixes for variants not in the map.
    stripped = re.sub(r"^(university of|univ of|u of)\s+", "", text)
    stripped = re.sub(r"\s+(university|college|u)$", "", stripped)
    stripped = SCHOOL_ALIASES.get(stripped, stripped)
    return stripped


def _ncaa_name_keys(name: str | None) -> set[str]:
    keys = person_name_keys(name)
    extras: set[str] = set()
    for key in keys:
        tokens = key.split()
        out: list[str] = []
        i = 0
        while i < len(tokens):
            if len(tokens[i]) == 1:
                j = i
                while j < len(tokens) and len(tokens[j]) == 1:
                    j += 1
                if j - i >= 2:
                    out.append("".join(tokens[i:j]))
                    out.extend(tokens[j:])
                    break
            out.append(tokens[i])
            i += 1
        extras.add(" ".join(out))
    return keys | extras


def _first_last_keys(name: str) -> tuple[set[str], set[str]]:
    keys = _ncaa_name_keys(name)
    firsts: set[str] = set()
    lasts: set[str] = set()
    for key in keys:
        tokens = key.split()
        if len(tokens) >= 2:
            firsts.add(" ".join(tokens[:-1]))
            firsts.add(tokens[0])
            lasts.add(tokens[-1])
            if len(tokens) >= 3:
                lasts.add(" ".join(tokens[-2:]))
        elif tokens:
            lasts.add(tokens[0])
    return firsts, lasts


def build_ncaa_features(picks: pd.DataFrame, ncaa: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Match pre-draft NCAA seasons to draft picks and build features.

    Pre-draft window: NCAA seasons ending in draft_year-3 through draft_year.
    Only pre-draft information is used; seasons after the draft are excluded.
    """
    from .nhl_draft import first_name_equivalent

    out_columns = [
        "draft_year",
        "overall_pick",
        "has_ncaa_pre_draft",
        "ncaa_pre_draft_seasons",
        "ncaa_draft_season_ppg_rel",
        "ncaa_career_ppg_rel",
        "ncaa_draft_season_ppg",
        "ncaa_draft_season_class_code",
        "ncaa_pre_draft_gp",
        "ncaa_latest_season_end",
    ]
    ncaa = ncaa.copy()
    ncaa["_school"] = ncaa["team"].map(normalize_school_name)
    name_parts = ncaa["player_name"].map(_first_last_keys).tolist()
    ncaa["_firsts"] = [parts[0] for parts in name_parts]
    ncaa["_lasts"] = [parts[1] for parts in name_parts]
    # Index exact (accent/nickname-key) matches and surname fallback.
    exact_index: dict[str, list[int]] = {}
    for idx, row in ncaa.iterrows():
        for key in _ncaa_name_keys(row["player_name"]):
            exact_index.setdefault(key, []).append(idx)
    last_index: dict[str, list[int]] = {}
    for idx, lasts in ncaa["_lasts"].items():
        for last in lasts:
            last_index.setdefault(last, []).append(idx)

    records = []
    unmatched_ncaa_league = []
    matched_by_fallback = []
    for pick in picks.itertuples(index=False):
        draft_year = int(pick.draft_year)
        school = normalize_school_name(getattr(pick, "amateur_club", ""))
        candidate_indices: set[int] = set()
        method = None
        # Exact/accent/initial-collapsed full-name candidates.
        for key in _ncaa_name_keys(pick.player_name):
            candidate_indices.update(exact_index.get(key, []))
        if candidate_indices:
            method = "exact_key"
        else:
            # Nickname fallback: surname + equivalent first name, within 4 seasons.
            firsts, lasts = _first_last_keys(pick.player_name)
            for last in lasts:
                for idx in last_index.get(last, []):
                    row = ncaa.loc[idx]
                    if not (draft_year - 3 <= int(row["season_end"]) <= draft_year):
                        continue
                    if any(
                        first_name_equivalent(a, b)
                        for a in firsts
                        for b in row["_firsts"]
                    ):
                        candidate_indices.add(idx)
            if candidate_indices:
                method = "nickname_fallback"
        if not candidate_indices:
            if (
                (2008 <= draft_year <= 2018 or draft_year >= 2025)
                and str(getattr(pick, "amateur_league", "")).upper()
                in {
                    "H-EAST", "H-WEST", "BIG10", "NCHC", "WCHA", "CCHA",
                    "ECAC", "NCAA", "AHA", "HOCKEY EAST", "ATLANTIC HOCKEY",
                }
                and str(getattr(pick, "position_code", "")) != "G"
            ):
                unmatched_ncaa_league.append(
                    {
                        "draft_year": draft_year,
                        "overall_pick": int(pick.overall_pick),
                        "player_name": pick.player_name,
                        "amateur_club": getattr(pick, "amateur_club", None),
                    }
                )
            continue
        cand = ncaa.loc[sorted(candidate_indices)].copy()
        cand = cand.loc[
            (cand["season_end"] <= draft_year) & (cand["season_end"] >= draft_year - 3)
        ].copy()
        if cand.empty:
            continue
        # Require the NCAA school to match the club the player was drafted from.
        # This prevents same-name players at different schools from matching.
        school_rows = cand.loc[cand["_school"] == school] if school else cand.iloc[0:0]
        if not school_rows.empty:
            cand = school_rows
        else:
            # If the draft club is missing/unmapped but the pick is explicitly from
            # an NCAA league and there is only one candidate school, allow it.
            league = str(getattr(pick, "amateur_league", "")).upper()
            ncaa_leagues = {
                "H-EAST", "H-WEST", "BIG10", "NCHW", "NCHC", "WCHA", "CCHA",
                "ECAC", "NCAA", "AHA", "HOCKEY EAST", "ATLANTIC HOCKEY",
            }
            if (not school or school in {"u", "university"}) and league in ncaa_leagues and cand["_school"].nunique() == 1:
                pass
            else:
                continue
        if method == "nickname_fallback":
            matched_by_fallback.append(
                {
                    "draft_year": draft_year,
                    "overall_pick": int(pick.overall_pick),
                    "player_name": pick.player_name,
                    "ncaa_name": cand.sort_values("season_end").iloc[-1]["player_name"],
                    "team": cand.sort_values("season_end").iloc[-1]["team"],
                }
            )
        latest = cand.sort_values(["season_end", "gp"], ascending=[False, False]).iloc[0]
        total_gp = float(cand["gp"].sum())
        total_points = float(cand["points"].sum())
        career_ppg = total_points / total_gp if total_gp > 0 else float("nan")
        league_ppg = (
            float(
                cand.groupby("season_end")["league_ppg"].first().mul(
                    cand.groupby("season_end")["gp"].sum()
                ).sum()
                / total_gp
            )
            if total_gp > 0
            else float("nan")
        )
        career_ppg_rel = career_ppg / league_ppg if total_gp > 0 and league_ppg else 0.0
        records.append(
            {
                "draft_year": draft_year,
                "overall_pick": int(pick.overall_pick),
                "has_ncaa_pre_draft": 1,
                "ncaa_pre_draft_seasons": int(cand["season_end"].nunique()),
                "ncaa_draft_season_ppg_rel": float(latest["ppg_rel"]),
                "ncaa_career_ppg_rel": float(career_ppg_rel),
                "ncaa_draft_season_ppg": float(latest["points_per_game"]),
                "ncaa_draft_season_class_code": float(latest["class_code"])
                if pd.notna(latest["class_code"])
                else 0.0,
                "ncaa_pre_draft_gp": total_gp,
                "ncaa_latest_season_end": int(latest["season_end"]),
            }
        )

    features = picks[["draft_year", "overall_pick"]].merge(
        pd.DataFrame(records), on=["draft_year", "overall_pick"], how="left"
    )
    features["has_ncaa_pre_draft"] = features["has_ncaa_pre_draft"].fillna(0).astype(int)
    for col in (
        "ncaa_pre_draft_seasons",
        "ncaa_draft_season_ppg_rel",
        "ncaa_career_ppg_rel",
        "ncaa_draft_season_ppg",
        "ncaa_draft_season_class_code",
        "ncaa_pre_draft_gp",
    ):
        features[col] = features[col].fillna(0.0)
    features["ncaa_pre_draft_seasons"] = features["ncaa_pre_draft_seasons"].astype(int)
    features["ncaa_pre_draft_gp"] = features["ncaa_pre_draft_gp"].astype(float)
    features["ncaa_latest_season_end"] = pd.to_numeric(
        features["ncaa_latest_season_end"], errors="coerce"
    ).astype("Int64")
    report = {
        "matched_picks": int(len(records)),
        "matched_picks_with_ncaa": int(features["has_ncaa_pre_draft"].sum()),
        "nickname_fallback_matches": matched_by_fallback,
        "unmatched_ncaa_league_skaters": unmatched_ncaa_league,
    }
    return features[out_columns], report
