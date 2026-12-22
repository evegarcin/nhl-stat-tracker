from pathlib import Path

import pytest

from nhl_tracker.sources import (
    DATA_KINDS,
    LANDING_URL,
    SourceDiscoveryError,
    discover_sources,
)

SEASON_KINDS = ("skaters", "goalies", "lines", "teams")


def _sample_html(*, missing: tuple[int, str] | None = None) -> str:
    links = []
    for season in (2024, 2025, 2026):
        for kind in SEASON_KINDS:
            if missing == (season, kind):
                continue
            links.append(
                f'<a href="moneypuck/playerData/seasonSummary/{season}/regular/{kind}.csv">x</a>'
            )
    bundles = "".join(
        f'<a href="https://peter-tanner.com/moneypuck/downloads/historicalOneRowPerSeason/'
        f'{kind}_2008_to_2024.zip">bundle</a>'
        for kind in SEASON_KINDS
    )
    return f"""
    <html><body>
      {bundles}
      {''.join(links)}
      <a href="moneypuck/playerData/playerBios/allPlayersLookup.csv">bios</a>
      <a href="https://peter-tanner.com/moneypuck/downloads/MoneyPuckDataDictionaryForPlayers.csv">dict</a>
      <script>
        var update = 'moneypuck/playerData/seasonSummary/update_date.txt';
      </script>
    </body></html>
    """


def test_discovers_bundles_and_only_uncovered_seasons():
    plan = discover_sources(_sample_html(), LANDING_URL)
    assert plan["seasons"] == list(range(2008, 2027))
    files = plan["files"]
    by_name = {f.logical_name: f for f in files}

    # Metadata + dimension sources.
    assert by_name["update_date.txt"].url == (
        "https://moneypuck.com/moneypuck/playerData/seasonSummary/update_date.txt"
    )
    assert by_name["update_date.txt"].optional is True
    assert by_name["bios.csv"].url == (
        "https://moneypuck.com/moneypuck/playerData/playerBios/allPlayersLookup.csv"
    )
    assert by_name["data_dictionary.csv"].url.startswith("https://peter-tanner.com/")

    # One historical bundle per kind, covering 2008-2024.
    bundles = [f for f in files if f.role == "historical_bundle"]
    assert {f.kind for f in bundles} == set(DATA_KINDS)
    for bundle in bundles:
        assert bundle.coverage == (2008, 2024)
        assert len(bundle.seasons) == 17
        assert bundle.expect == "zip"

    # 2024 is bundle-covered; only 2025 and 2026 need direct season requests.
    season_files = [f for f in files if f.role == "season_file"]
    assert {(season, f.kind) for f in season_files for season in f.seasons} == {
        (season, kind) for season in (2025, 2026) for kind in DATA_KINDS
    }
    assert all("/2024/" not in f.url for f in season_files)
    assert by_name["seasons/2026/skaters.csv"].url == (
        "https://moneypuck.com/moneypuck/playerData/seasonSummary/2026/regular/skaters.csv"
    )
    assert by_name["seasons/2026/skaters.csv"].required_columns


def test_missing_kind_for_an_uncovered_season_fails_loudly():
    with pytest.raises(SourceDiscoveryError, match="goalies.*2026"):
        discover_sources(_sample_html(missing=(2026, "goalies")), LANDING_URL)


def test_missing_bios_link_fails_loudly():
    html = _sample_html().replace("allPlayersLookup.csv", "somethingElse.csv")
    with pytest.raises(SourceDiscoveryError, match="allPlayersLookup"):
        discover_sources(html, LANDING_URL)


def test_real_saved_page_if_present():
    page = Path("data/raw/data.htm")
    if not page.is_file():
        pytest.skip("Run the build once to save data/raw/data.htm")
    plan = discover_sources(page.read_text(errors="replace"), LANDING_URL)
    assert plan["seasons"][0] == 2008
    assert 2026 in plan["seasons"]
    for kind in DATA_KINDS:
        assert any(f.kind == kind for f in plan["files"])
