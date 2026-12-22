"""Discover MoneyPuck's directly linked season-summary downloads.

We deliberately use only files the data page links to. Direct per-season CSVs
are used for seasons not covered by MoneyPuck's historical bundles, which keeps
the number of requests small (currently 2 seasons + 4 bundles instead of 76
season files).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

LANDING_URL = "https://moneypuck.com/data.htm"
DATA_KINDS = ("skaters", "goalies", "lines", "teams")

SEASON_LINK_RE = re.compile(
    r"/seasonSummary/(?P<season>\d{4})/regular/(?P<kind>skaters|goalies|lines|teams)\.csv$"
)
BUNDLE_LINK_RE = re.compile(
    r"/historicalOneRowPerSeason/(?P<kind>skaters|goalies|lines|teams)_"
    r"(?P<start>\d{4})_to_(?P<end>\d{4})\.zip$"
)
BIOS_LINK_RE = re.compile(r"/playerBios/allPlayersLookup\.csv$")
DICTIONARY_LINK_RE = re.compile(r"/MoneyPuckDataDictionaryForPlayers\.csv$")
UPDATE_TIME_RE = re.compile(
    r"""['"]([^'"]*moneypuck/playerData/seasonSummary/update_date\.txt)['"]"""
)

REQUIRED_COLUMNS = {
    "skaters": ("playerId", "season", "team", "position", "situation"),
    "goalies": ("playerId", "season", "team", "position", "situation"),
    "lines": ("lineId", "season", "team", "name", "position", "situation"),
    "teams": ("team", "season", "situation"),
    "bios": ("playerId", "name", "position"),
    "dictionary": (),
}


class SourceDiscoveryError(RuntimeError):
    """Raised when the MoneyPuck page no longer has the downloads we expect."""


@dataclass(frozen=True)
class SourceFile:
    logical_name: str
    kind: str
    role: str
    url: str
    expect: str  # "csv", "zip", "text", "html"
    seasons: tuple[int, ...] = ()
    coverage: tuple[int, int] | None = None
    optional: bool = False
    required_columns: tuple[str, ...] = ()

    def manifest_entry(self) -> dict:
        """The discoverable fields needed to validate and consume a cached file."""
        return {
            "logical_name": self.logical_name,
            "kind": self.kind,
            "role": self.role,
            "url": self.url,
            "seasons": list(self.seasons),
            "coverage": list(self.coverage) if self.coverage else None,
            "required_columns": list(self.required_columns),
            "expect": self.expect,
        }


def _link_kind(href: str) -> tuple[str, tuple] | None:
    """Classify one anchor URL, or return None for links we do not use."""
    path = urlparse(href).path
    match = SEASON_LINK_RE.search(path)
    if match:
        return "season", (int(match.group("season")), match.group("kind"))
    match = BUNDLE_LINK_RE.search(path)
    if match:
        return "bundle", (
            match.group("kind"),
            int(match.group("start")),
            int(match.group("end")),
        )
    if BIOS_LINK_RE.search(path):
        return "bios", ()
    if DICTIONARY_LINK_RE.search(path):
        return "dictionary", ()
    return None


def discover_sources(html: str, page_url: str = LANDING_URL) -> dict:
    """Parse the download page into a minimal, de-duplicated download plan.

    Returns ``{"seasons": [...], "files": [SourceFile, ...]}``.

    Historical bundles cover 2008-2024 for each dataset kind. Per-season CSVs
    are planned only for seasons the relevant bundle does not cover.
    """
    soup = BeautifulSoup(html, "html.parser")

    season_links: dict[tuple[int, str], str] = {}
    bundle_links: dict[str, tuple[int, int, str]] = {}
    bios_url: str | None = None
    dictionary_url: str | None = None

    for anchor in soup.find_all("a", href=True):
        url = urljoin(page_url, anchor["href"])
        found = _link_kind(url)
        if not found:
            continue
        kind, payload = found
        if kind == "season":
            season, data_kind = payload
            season_links.setdefault((season, data_kind), url)
        elif kind == "bundle":
            data_kind, start, end = payload
            existing = bundle_links.get(data_kind)
            if existing is None or (start, end) > existing[:2]:
                bundle_links[data_kind] = (start, end, url)
        elif kind == "bios":
            bios_url = bios_url or url
        elif kind == "dictionary":
            dictionary_url = dictionary_url or url

    if bios_url is None:
        raise SourceDiscoveryError("MoneyPuck page no longer links allPlayersLookup.csv")
    if dictionary_url is None:
        raise SourceDiscoveryError(
            "MoneyPuck page no longer links MoneyPuckDataDictionaryForPlayers.csv"
        )

    covered_seasons: set[int] = set()
    plan: list[SourceFile] = []

    update_match = UPDATE_TIME_RE.search(html)
    if update_match:
        plan.append(
            SourceFile(
                logical_name="update_date.txt",
                kind="metadata",
                role="source_update_time",
                url=urljoin(page_url, update_match.group(1)),
                expect="text",
                optional=True,
            )
        )

    plan.extend(
        [
            SourceFile(
                logical_name="bios.csv",
                kind="bios",
                role="player_bios",
                url=bios_url,
                expect="csv",
                required_columns=REQUIRED_COLUMNS["bios"],
            ),
            SourceFile(
                logical_name="data_dictionary.csv",
                kind="dictionary",
                role="data_dictionary",
                url=dictionary_url,
                expect="csv",
            ),
        ]
    )

    for kind in DATA_KINDS:
        bundle = bundle_links.get(kind)
        if bundle is None:
            continue
        start, end, url = bundle
        filename = urlparse(url).path.rsplit("/", 1)[-1]
        coverage = tuple(range(start, end + 1))
        covered_seasons.update(coverage)
        plan.append(
            SourceFile(
                logical_name=f"historical/{filename}",
                kind=kind,
                role="historical_bundle",
                url=url,
                expect="zip",
                seasons=tuple(range(start, end + 1)),
                coverage=(start, end),
            )
        )

    for (season, kind), url in sorted(season_links.items()):
        covered_seasons.add(season)
        bundle = bundle_links.get(kind)
        if bundle is not None and bundle[0] <= season <= bundle[1]:
            continue
        plan.append(
            SourceFile(
                logical_name=f"seasons/{season}/{kind}.csv",
                kind=kind,
                role="season_file",
                url=url,
                expect="csv",
                seasons=(season,),
                required_columns=REQUIRED_COLUMNS[kind],
            )
        )

    if not season_links:
        raise SourceDiscoveryError("No season-summary CSV links found on MoneyPuck page")

    all_seasons = sorted(covered_seasons)
    if all_seasons != list(range(all_seasons[0], all_seasons[-1] + 1)):
        raise SourceDiscoveryError(f"Season coverage has gaps: {all_seasons}")

    for season in all_seasons:
        for kind in DATA_KINDS:
            bundle = bundle_links.get(kind)
            covered_by_bundle = bundle is not None and bundle[0] <= season <= bundle[1]
            if not covered_by_bundle and (season, kind) not in season_links:
                raise SourceDiscoveryError(
                    f"Missing {kind} download for season {season} "
                    "(not in a historical bundle or a per-season link)"
                )

    return {"seasons": all_seasons, "files": plan}
