"""Tests for incremental MoneyPuck/NHL updates."""

import hashlib
import json
import shutil
import sqlite3
from pathlib import Path

from nhl_tracker import download as download_mod
from nhl_tracker import update as update_mod


def _old_csv():
    return b"playerId,season,team,position,situation\n1,2026,EDM,C,all\n"


def _new_csv():
    return (
        b"playerId,season,team,position,situation\n"
        b"1,2026,EDM,C,all\n2,2026,EDM,D,all\n"
    )


def test_refresh_current_season_summary_updates_changed_files(tmp_path, monkeypatch):
    raw_path = tmp_path / "seasons" / "2026" / "skaters.csv"
    raw_path.parent.mkdir(parents=True)
    old = _old_csv()
    raw_path.write_bytes(old)
    manifest = {
        "source_updated_at": "2026-12-24 06:52:02-05:00",
        "downloaded_at_utc": "2026-12-24T16:54:36+00:00",
        "files": [
            {
                "logical_name": "seasons/2026/skaters.csv",
                "kind": "skaters",
                "role": "season_file",
                "url": "https://example.test/2026/skaters.csv",
                "raw_path": "seasons/2026/skaters.csv",
                "required_columns": ["playerId", "season", "team", "position", "situation"],
                "bytes": len(old),
                "sha256": hashlib.sha256(old).hexdigest(),
                "downloaded_at_utc": "2026-12-24T16:54:36+00:00",
            }
        ],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    state = {"content": _new_csv()}

    class FakeDownloader:
        def __init__(self, **_kwargs):
            pass

        def get(self, url, *, expect, required_columns=()):
            assert expect == "csv"
            assert "playerId" in required_columns
            return state["content"], {"content_type": "text/csv"}

    monkeypatch.setattr(download_mod, "PoliteDownloader", FakeDownloader)
    updated, changed, names = download_mod.refresh_current_season_summary(
        tmp_path, 2026, delay=0
    )
    assert changed is True
    assert names == ["seasons/2026/skaters.csv"]
    assert raw_path.read_bytes() == _new_csv()
    assert updated["files"][0]["sha256"] == hashlib.sha256(_new_csv()).hexdigest()
    assert updated["source_updated_at"] == manifest["source_updated_at"]
    assert updated["last_summary_refresh_utc"]

    updated_again, changed_again, names_again = download_mod.refresh_current_season_summary(
        tmp_path, 2026, delay=0
    )
    assert changed_again is False
    assert names_again == []
    assert updated_again["files"][0]["sha256"] == updated["files"][0]["sha256"]


def test_run_update_rebuilds_base_when_summary_files_change(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    db_path = data_dir / "nhl.db"
    with sqlite3.connect(db_path) as con:
        con.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        con.commit()
    raw_manifest = {
        "source_updated_at": "2026-12-24 06:52:02-05:00",
        "downloaded_at_utc": "2026-12-24T16:54:36+00:00",
        "files": [
            {
                "logical_name": "update_date.txt",
                "url": "https://example.test/update_date.txt",
            }
        ],
    }
    (raw_dir / "manifest.json").write_text(json.dumps(raw_manifest))

    class FakeDownloader:
        def __init__(self, **_kwargs):
            pass

        def get(self, url, *, expect, required_columns=()):
            assert expect == "text"
            return b"2026-12-27 16:21:32-05:00\n", {}

    monkeypatch.setattr(update_mod, "PoliteDownloader", FakeDownloader)
    monkeypatch.setattr(
        update_mod,
        "refresh_current_season_summary",
        lambda raw_dir, season, manifest, **kwargs: (
            {**manifest, "last_summary_refresh_utc": "now"},
            True,
            ["seasons/2026/skaters.csv"],
        ),
    )
    monkeypatch.setattr(
        update_mod,
        "refresh_current_game_log",
        lambda *args, **kwargs: ({"files": []}, False),
    )
    calls = {"build": 0, "model": 0, "team": 0, "playoffs": 0}

    def fake_build(args):
        calls["build"] += 1
        shutil.copyfile(db_path, Path(args.db))
        return 0

    def fake_model(_db, _data, **_kwargs):
        calls["model"] += 1
        return {"current_rows": 1, "prospect_rows": 1}

    def fake_team(_db, _data, **_kwargs):
        calls["team"] += 1
        return {"teams": 32}

    def fake_playoffs(_db, _data, **_kwargs):
        calls["playoffs"] += 1
        return {"title_favorite": "CAR"}

    monkeypatch.setattr("nhl_tracker.cli.run_build", fake_build)
    monkeypatch.setattr("nhl_tracker.model_report.run_prediction_pipeline", fake_model)
    monkeypatch.setattr(update_mod, "run_team_analysis_pipeline", fake_team)
    monkeypatch.setattr(update_mod, "run_playoff_pipeline", fake_playoffs)

    result = update_mod.run_update(
        db_path, data_dir, force=False, delay=0, refresh_context=False
    )
    assert result["ran_build"] is True
    assert result["database_swapped"] is True
    assert result["season_files_changed"] is True
    assert result["ran_model"] is True
    assert result["ran_team_analysis"] is True
    assert result["ran_playoffs"] is True
    assert result["status"] == "updated"
    assert calls == {"build": 1, "model": 1, "team": 1, "playoffs": 1}
    assert any("summary files" in message for message in result["messages"])
    with sqlite3.connect(db_path) as con:
        metadata = dict(con.execute("SELECT key, value FROM metadata").fetchall())
    assert metadata["source_updated_at"] == "2026-12-27 16:21:32-05:00"
    assert metadata["last_data_pulled_utc"] == result["finished_at_utc"]
    assert metadata["last_update_status"] == "updated"
