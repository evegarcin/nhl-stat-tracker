"""NHL Scouting Combine top-10 results: historical lists + official 2026 PDF.

Historical drafts 2008-2018 use the top-10 result lists compiled by
Topend Sports from the NHL's combine results (varies by year as tests changed).
The 2026 class uses the NHL's official 2026 Scouting Combine fitness-results
PDF from media.nhl.com (top 25 per test; top 10 are retained to match the
historical feature definition).

No complete all-invitee, all-test historical table is publicly available for
2008-2018, so the combine features measure top-10 event finishes rather than
every invitee's raw test value. Missing means "not top 10 in that event".
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from bs4 import BeautifulSoup

from .download import DownloadError, PayloadError, PoliteDownloader, _atomic_write, _sha256
from .nhl_draft import person_name_keys, position_group

LOGGER = logging.getLogger(__name__)

COMBINE_SCHEMA_VERSION = 1
COMBINE_HISTORY_YEARS = tuple(range(2008, 2019))
COMBINE_TARGET_YEAR = 2026
TOPSPORTS_URL = "https://topendsports.com/sport/icehockey/nhl-combine-results-{year}.htm"
NHL_2026_COMBINE_PDF_URL = (
    "https://media.nhl.com/site/vasset/public/attachments/2026/06/19913/"
    "FitnessResults_060626___FINAL.pdf"
)
COMBINE_USER_AGENT = (
    "nhl-stat-tracker/0.4 (personal, non-commercial research; "
    "polite cached downloader for public NHL combine result pages/PDF)"
)
ANTHRO_KEYWORDS = ("height", "weight", "wingspan", "body fat", "bodyfat", "skinfold")
EXCLUDE_KEYWORDS = ("functional movement", "fms")
GENERIC_HEADINGS = {
    "top-10 lists",
    "advertisement disclosure",
    "related pages",
    "hockey extra",
    "sport extra",
}
PDF_2026_HEADINGS = {
    "Horizontal Jump",
    "Aerobic Fitness (VO2max)",
    "Pro Agility – Left Time (sec)",
    "Pro Agility – Right Time (sec)",
    "Isokinetic Squat",
    "10m Sprint",
    "Anaerobic Fitness – Peak Power Output (watts/kg)",
    "Wingspan",
    "Anaerobic Fitness: Fatigue Index",
    "Force Plate No Arm Jump",
    "Force Plate – Vertical Jump",
    "Bench Press Power",
    "Right Hand Grip",
    "Left Hand Grip",
    "Pull-Ups",
}
PDF_ENTRY_RE = re.compile(r"^(?P<last>[^,]+),\s*(?P<first>.+?)\s+(?P<value>-?\d+(?:\.\d+)?)\s*$")
LONG_COLUMNS = [
    "draft_year",
    "test_name",
    "test_group",
    "rank",
    "player_name",
    "value_text",
    "value_numeric",
    "source_url",
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value).replace("\xa0", " ")).strip()


PERFORMANCE_KEYWORDS = (
    "bench press", "push up", "push-up", "pull up", "pull-up", "curl",
    "jump", "agility", "wingate", "vo 2", "vo2", "grip", "medicine ball",
    "sit and reach", "hand-eye", "hand eye", "sprint", "squat", "force plate",
    "isokinetic", "skating", "push ups", "pull ups", "curls ups",
)


def classify_test(context: str) -> str:
    text = context.lower()
    if any(keyword in text for keyword in EXCLUDE_KEYWORDS):
        return "other"
    # A strength test can mention body weight (e.g. bench press @ 50% body
    # weight); performance-test keywords take precedence over the size filter.
    if any(keyword in text for keyword in PERFORMANCE_KEYWORDS):
        return "performance"
    if any(keyword in text for keyword in ANTHRO_KEYWORDS):
        return "anthropometric"
    return "performance"


def _parse_numeric(value) -> float:
    text = _clean_text(value).replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group()) if match else float("nan")


def _parse_top10_table(table) -> list[dict]:
    rows = table.find_all("tr")
    if not rows:
        return []
    header_index = None
    headers: list[str] = []
    for i, row in enumerate(rows):
        cells = [_clean_text(c.get_text(" ")) for c in row.find_all(["th", "td"])]
        if any(c.lower() == "rank" for c in cells) and any(
            "player" in c.lower() or c.lower() == "name" or "last name" in c.lower()
            for c in cells
        ):
            header_index, headers = i, cells
            break
    if header_index is None:
        return []
    lower_headers = [h.lower() for h in headers]
    rank_idx = next(i for i, h in enumerate(lower_headers) if h == "rank")
    name_idx = next(
        i
        for i, h in enumerate(lower_headers)
        if "player" in h or h == "name" or "last name" in h
    )
    # Tables that list only surnames cannot be matched reliably to draft picks.
    if "last name" in lower_headers[name_idx]:
        return []
    value_indices = [
        i for i in range(len(headers)) if i not in (rank_idx, name_idx)
    ]
    records = []
    for row in rows[header_index + 1 :]:
        cells = [_clean_text(c.get_text(" ")) for c in row.find_all("td")]
        if len(cells) < len(headers):
            continue
        try:
            rank = int(float(cells[rank_idx]))
        except (TypeError, ValueError):
            continue
        if rank < 1 or rank > 10:
            continue
        name = cells[name_idx]
        if not name:
            continue
        value_text = ""
        value_numeric = float("nan")
        for idx in value_indices:
            candidate = cells[idx]
            if candidate and re.search(r"\d", candidate):
                value_text = candidate
                value_numeric = _parse_numeric(candidate)
                break
        records.append(
            {
                "rank": rank,
                "player_name": name,
                "value_text": value_text,
                "value_numeric": value_numeric,
            }
        )
    return records


def parse_topsports_combine_page(html: str, year: int) -> tuple[pd.DataFrame, list[str]]:
    """Parse one Topend Sports year page into long top-10 records."""
    soup = BeautifulSoup(html, "html.parser")
    headings: list[tuple[int, str]] = []
    records: list[dict] = []
    skipped: list[str] = []
    source_url = TOPSPORTS_URL.format(year=year)
    for element in soup.find_all(["h1", "h2", "h3", "h4", "h5", "table"]):
        if element.name in {"h1", "h2", "h3", "h4", "h5"}:
            text = _clean_text(element.get_text(" "))
            if text:
                level = int(element.name[1])
                while headings and headings[-1][0] >= level:
                    headings.pop()
                headings.append((level, text))
            continue
        # Use the current heading path; drop generic page boilerplate.
        context_parts = [
            text
            for _, text in headings
            if text.lower() not in GENERIC_HEADINGS
            and "combine results" not in text.lower()
            and "entry draft combine results" not in text.lower()
        ]
        context = " | ".join(context_parts)
        rows = _parse_top10_table(element)
        if not rows:
            continue
        test_name = " / ".join(context_parts[-2:]) if context_parts else f"test_{len(records)}"
        group = classify_test(context)
        for row in rows:
            records.append(
                {
                    "draft_year": int(year),
                    "test_name": test_name,
                    "test_group": group,
                    **row,
                    "source_url": source_url,
                }
            )
    frame = pd.DataFrame(records, columns=LONG_COLUMNS)
    if frame.empty:
        skipped.append(f"{year}: no top-10 tables parsed")
    return frame, skipped


def parse_nhl_combine_pdf(text: str, year: int, source_url: str) -> pd.DataFrame:
    """Parse the NHL's 2026 fitness-results PDF text into top-10 records."""
    records: list[dict] = []
    current_test: str | None = None
    rank = 0
    for raw_line in text.splitlines():
        line = _clean_text(raw_line)
        if not line:
            continue
        if line in PDF_2026_HEADINGS:
            current_test = line
            rank = 0
            continue
        if current_test is None:
            continue
        match = PDF_ENTRY_RE.match(line)
        if not match:
            continue
        rank += 1
        if rank > 10:
            continue
        first = re.sub(r"\([^)]*\)", "", match.group("first")).strip()
        last = match.group("last").strip()
        player_name = f"{first.title()} {last.title()}"
        group = classify_test(current_test)
        value_text = match.group("value")
        records.append(
            {
                "draft_year": int(year),
                "test_name": current_test,
                "test_group": group,
                "rank": rank,
                "player_name": player_name,
                "value_text": value_text,
                "value_numeric": float(value_text),
                "source_url": source_url,
            }
        )
    return pd.DataFrame(records, columns=LONG_COLUMNS)


def _read_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text())
        return manifest if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return None


def _valid_page(content: bytes, year: int) -> None:
    if not content:
        raise PayloadError(f"combine {year}: empty response")
    if b"<html" not in content[:4096].lower():
        raise PayloadError(f"combine {year}: response is not HTML")
    soup = BeautifulSoup(content.decode("utf-8", errors="replace"), "html.parser")
    title = _clean_text(soup.title.get_text()) if soup.title else ""
    if "combine" not in title.lower() or str(year) not in title:
        raise PayloadError(f"combine {year}: unexpected page title {title!r}")
    frame, _ = parse_topsports_combine_page(
        content.decode("utf-8", errors="replace"), year
    )
    if frame.empty:
        raise PayloadError(f"combine {year}: no top-10 tables parsed")


def _manifest_valid(manifest: dict, raw_dir: Path, history_years: list[int], target_year: int) -> bool:
    try:
        if manifest.get("schema_version") != COMBINE_SCHEMA_VERSION:
            return False
        entries = {e["logical_name"]: e for e in manifest.get("files", [])}
        for year in history_years:
            entry = entries[f"results_{year}.html"]
            path = raw_dir / entry["raw_path"]
            content = path.read_bytes()
            if len(content) != entry["bytes"] or _sha256(content) != entry["sha256"]:
                return False
            _valid_page(content, year)
        if target_year == COMBINE_TARGET_YEAR:
            entry = entries[f"nhl_{target_year}_results.pdf"]
            content = (raw_dir / entry["raw_path"]).read_bytes()
            if not content.startswith(b"%PDF"):
                return False
        return True
    except (KeyError, OSError, PayloadError, TypeError, ValueError):
        return False


def download_combine_data(
    raw_dir: Path,
    *,
    history_years: list[int] | tuple[int, ...] = COMBINE_HISTORY_YEARS,
    target_year: int | None = COMBINE_TARGET_YEAR,
    refresh: bool = False,
    delay: float = 1.5,
    timeout: float = 60.0,
    max_retries: int = 4,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Cache combine result pages/PDF and return the manifest."""
    raw_dir = Path(raw_dir)
    years = sorted(int(y) for y in history_years)
    manifest_path = raw_dir / "manifest.json"
    old = _read_manifest(manifest_path)
    if (
        not refresh
        and old
        and _manifest_valid(old, raw_dir, years, target_year or 0)
    ):
        LOGGER.info("Using cached combine data in %s (no network requests)", raw_dir)
        return old

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        user_agent=COMBINE_USER_AGENT,
        sleep=sleep,
    )
    old_entries = {e["logical_name"]: e for e in (old or {}).get("files", [])}
    entries: list[dict] = []

    for year in years:
        rel_path = f"results_{year}.html"
        path = raw_dir / rel_path
        previous = old_entries.get(rel_path)
        content = None
        headers: dict[str, Any] = {}
        if not refresh and previous and path.is_file():
            try:
                cached = path.read_bytes()
                _valid_page(cached, year)
                if len(cached) == previous.get("bytes") and _sha256(cached) == previous.get("sha256"):
                    content = cached
                    headers = {
                        "content_type": previous.get("content_type"),
                        "last_modified": previous.get("last_modified"),
                    }
                    LOGGER.info("Using cached combine results %s", year)
            except (OSError, PayloadError):
                content = None
        if content is None:
            LOGGER.info("Downloading combine results %s", year)
            url = TOPSPORTS_URL.format(year=year)
            last_error = None
            for attempt in range(max_retries + 1):
                try:
                    content, headers = downloader.get(url, expect="html")
                    _valid_page(content, year)
                    break
                except (DownloadError, PayloadError) as exc:
                    last_error = exc
                    content = None
                    if attempt < max_retries:
                        downloader._sleep(min(60.0, downloader.backoff * (2**attempt)))
            if content is None:
                raise DownloadError(f"Could not fetch combine results {year}: {last_error}")
            _atomic_write(path, content)
        entries.append(
            {
                "logical_name": rel_path,
                "kind": "combine_top10_html",
                "draft_year": year,
                "url": TOPSPORTS_URL.format(year=year),
                "raw_path": rel_path,
                "bytes": len(content),
                "sha256": _sha256(content),
                "content_type": headers.get("content_type") or headers.get("Content-Type"),
                "last_modified": headers.get("last_modified") or headers.get("Last-Modified"),
                "downloaded_at_utc": _now(),
            }
        )

    if target_year == COMBINE_TARGET_YEAR:
        rel_path = f"nhl_{target_year}_results.pdf"
        path = raw_dir / rel_path
        previous = old_entries.get(rel_path)
        content = None
        headers = {}
        if not refresh and previous and path.is_file():
            cached = path.read_bytes()
            if (
                cached.startswith(b"%PDF")
                and len(cached) == previous.get("bytes")
                and _sha256(cached) == previous.get("sha256")
            ):
                content = cached
                headers = {
                    "content_type": previous.get("content_type"),
                    "last_modified": previous.get("last_modified"),
                }
                LOGGER.info("Using cached NHL %s combine PDF", target_year)
        if content is None:
            LOGGER.info("Downloading official NHL %s combine results PDF", target_year)
            content, headers = downloader.get(NHL_2026_COMBINE_PDF_URL, expect="pdf")
            _atomic_write(path, content)
        entries.append(
            {
                "logical_name": rel_path,
                "kind": "combine_official_pdf",
                "draft_year": target_year,
                "url": NHL_2026_COMBINE_PDF_URL,
                "raw_path": rel_path,
                "bytes": len(content),
                "sha256": _sha256(content),
                "content_type": headers.get("content_type") or headers.get("Content-Type"),
                "last_modified": headers.get("last_modified") or headers.get("Last-Modified"),
                "downloaded_at_utc": _now(),
            }
        )

    manifest = {
        "schema_version": COMBINE_SCHEMA_VERSION,
        "downloaded_at_utc": _now(),
        "history_years": years,
        "target_year": target_year,
        "sources": {
            "history": "Topend Sports NHL Combine results pages (top-10 lists)",
            "target_pdf": NHL_2026_COMBINE_PDF_URL,
        },
        "files": entries,
    }
    _atomic_write(manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    LOGGER.info("Saved combine manifest to %s", manifest_path)
    return manifest


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def load_combine_top10(raw_dir: Path, manifest: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """Load all cached combine top-10 tables into one long DataFrame."""
    raw_dir = Path(raw_dir)
    if manifest is None:
        manifest_path = raw_dir / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"{manifest_path} not found; run `python -m nhl_tracker model` first")
        manifest = json.loads(manifest_path.read_text())
    frames = []
    skipped: list[str] = []
    for entry in manifest["files"]:
        path = raw_dir / entry["raw_path"]
        year = int(entry["draft_year"])
        if entry["kind"] == "combine_top10_html":
            html = path.read_text(errors="replace")
            _valid_page(path.read_bytes(), year)
            frame, notes = parse_topsports_combine_page(html, year)
            frames.append(frame)
            skipped.extend(notes)
        elif entry["kind"] == "combine_official_pdf":
            text = _pdf_text(path)
            frames.append(parse_nhl_combine_pdf(text, year, entry["url"]))
    frame = pd.concat(frames, ignore_index=True)
    # Canonicalize names: Topend pages occasionally use "Last, First".
    def canonical_name(value: str) -> str:
        text = _clean_text(value)
        if "," in text and not re.search(r"\d", text):
            last, first = [part.strip() for part in text.split(",", 1)]
            return f"{first} {last}"
        return text

    frame["player_name"] = frame["player_name"].map(canonical_name)
    frame["name_keys"] = frame["player_name"].map(person_name_keys)
    frame["name_key"] = frame["name_keys"].map(lambda s: next(iter(s), ""))
    frame["draft_year"] = frame["draft_year"].astype(int)
    frame["rank"] = frame["rank"].astype(int)
    frame = frame.sort_values(["draft_year", "test_name", "rank", "player_name"]).reset_index(drop=True)
    tests_per_year = (
        frame.loc[frame["test_group"] == "performance"]
        .groupby("draft_year")["test_name"]
        .nunique()
        .astype(int)
        .to_dict()
    )
    meta = {
        "history_years": [int(y) for y in manifest.get("history_years", [])],
        "target_year": manifest.get("target_year"),
        "sources": manifest.get("sources", {}),
        "rows": int(len(frame)),
        "tests_per_year": {str(k): int(v) for k, v in tests_per_year.items()},
        "skipped_pages": skipped,
    }
    return frame, meta


def build_combine_features(
    picks: pd.DataFrame, combine_top10: pd.DataFrame
) -> tuple[pd.DataFrame, dict]:
    """Match combine top-10 rows to draft picks and build per-pick features.

    Returns a feature frame keyed by (draft_year, overall_pick) and a match report.
    ``combine_perf_score`` averages (11 - rank) / 10 over every performance test
    available in that draft year, counting 0 for tests where the player was not
    top 10.
    """
    out_columns = [
        "draft_year",
        "overall_pick",
        "combine_perf_top10_count",
        "combine_perf_score",
        "combine_perf_best_rank",
        "combine_any_perf_top10",
    ]
    picks = picks.copy()
    picks["_name_keys"] = picks["player_name"].map(person_name_keys)
    picks["_pos_group"] = picks["position_code"].map(position_group)
    perf = combine_top10.loc[combine_top10["test_group"] == "performance"].copy()
    # Keep only the best rank per player/test/year if a page repeats a row.
    perf = perf.sort_values(["draft_year", "test_name", "rank"])
    perf = perf.drop_duplicates(["draft_year", "test_name", "name_key"], keep="first")

    tests_per_year = (
        perf.groupby("draft_year")["test_name"].nunique().astype(int).to_dict()
    )
    matched_rows: list[dict] = []
    unmatched: list[dict] = []
    for year, group in perf.groupby("draft_year"):
        year_picks = picks.loc[picks["draft_year"] == year]
        lookup: dict[str, list[int]] = {}
        for idx, pick in year_picks.iterrows():
            for key in pick["_name_keys"]:
                lookup.setdefault(key, []).append(idx)
        for row in group.itertuples(index=False):
            candidate_indices = sorted(
                {idx for key in row.name_keys for idx in lookup.get(key, [])}
            )
            if len(candidate_indices) == 1:
                matched_rows.append(
                    {
                        "draft_year": int(year),
                        "test_name": row.test_name,
                        "rank": int(row.rank),
                        "overall_pick": int(picks.at[candidate_indices[0], "overall_pick"]),
                    }
                )
            else:
                unmatched.append(
                    {
                        "draft_year": int(year),
                        "test_name": row.test_name,
                        "rank": int(row.rank),
                        "player_name": row.player_name,
                        "candidate_count": len(candidate_indices),
                    }
                )

    matched = pd.DataFrame(
        matched_rows, columns=["draft_year", "test_name", "rank", "overall_pick"]
    )
    if matched.empty:
        features = picks[["draft_year", "overall_pick"]].copy()
        features["combine_perf_top10_count"] = 0
        features["combine_perf_score"] = 0.0
        features["combine_perf_best_rank"] = pd.NA
        features["combine_any_perf_top10"] = 0
        return features[out_columns], {"unmatched": unmatched, "matched_rows": 0}

    matched["rank_score"] = (11.0 - matched["rank"]) / 10.0
    agg = (
        matched.groupby(["draft_year", "overall_pick"], as_index=False)
        .agg(
            combine_perf_top10_count=("test_name", "nunique"),
            rank_score_sum=("rank_score", "sum"),
            combine_perf_best_rank=("rank", "min"),
        )
    )
    agg["combine_perf_score"] = agg.apply(
        lambda r: r["rank_score_sum"] / tests_per_year.get(int(r["draft_year"]), 1),
        axis=1,
    )
    agg["combine_any_perf_top10"] = 1
    features = picks[["draft_year", "overall_pick"]].merge(
        agg[
            [
                "draft_year",
                "overall_pick",
                "combine_perf_top10_count",
                "combine_perf_score",
                "combine_perf_best_rank",
                "combine_any_perf_top10",
            ]
        ],
        on=["draft_year", "overall_pick"],
        how="left",
    )
    features["combine_perf_top10_count"] = features["combine_perf_top10_count"].fillna(0).astype(int)
    features["combine_perf_score"] = features["combine_perf_score"].fillna(0.0).astype(float)
    features["combine_any_perf_top10"] = features["combine_any_perf_top10"].fillna(0).astype(int)
    features["combine_perf_best_rank"] = pd.to_numeric(
        features["combine_perf_best_rank"], errors="coerce"
    ).astype("Int64")
    report = {
        "matched_rows": int(len(matched)),
        "unmatched_rows": int(len(unmatched)),
        "unmatched_examples": unmatched[:25],
        "tests_per_year": {str(k): int(v) for k, v in tests_per_year.items()},
    }
    return features[out_columns], report
