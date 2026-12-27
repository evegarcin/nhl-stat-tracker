"""Incremental updater: follow MoneyPuck game logs, standings, and injuries.

Designed for the local dashboard's background thread and `python -m nhl_tracker update`.
A check is polite:

* one tiny MoneyPuck `update_date.txt` request,
* one request each for NHL standings and ESPN injuries,
* if MoneyPuck's update timestamp changed (or `force=True`), one current-season
  game-log ZIP is refreshed before refitting models/team analysis.

When nothing changed, no model refit happens. Model refits only happen once per
MoneyPuck update.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from .download import (
    PoliteDownloader,
    _atomic_write,
    _sha256,
    refresh_current_season_summary,
    validate_payload,
)
from .game_logs import refresh_current_game_log
from .current_model import CURRENT_SEASON
from .playoffs import run_playoff_pipeline
from .team_analysis import (
    _context_manifest_valid,
    _read_context_manifest,
    context_semantic_hashes,
    download_nhl_context,
    run_team_analysis_pipeline,
)

LOGGER = logging.getLogger(__name__)

DEFAULT_UPDATE_INTERVAL_MINUTES = 15


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: Path, payload: dict) -> None:
    _atomic_write(path, (json.dumps(payload, indent=2) + "\n").encode("utf-8"))


def _metadata_update(db_path: Path, values: dict[str, str]) -> None:
    con = sqlite3.connect(db_path)
    try:
        con.executemany(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            [(str(k), str(v)) for k, v in values.items()],
        )
        con.commit()
    finally:
        con.close()


def _source_url_for_update_time(raw_manifest: dict) -> str | None:
    for entry in raw_manifest.get("files", []):
        if entry.get("logical_name") == "update_date.txt":
            return entry.get("url")
    return None


def run_update(
    db_path: Path,
    data_dir: Path,
    *,
    force: bool = False,
    delay: float = 1.0,
    refresh_context: bool = True,
) -> dict:
    """Check MoneyPuck/NHL/ESPN sources and refit only if something changed."""
    db_path = Path(db_path)
    data_dir = Path(data_dir)
    raw_dir = data_dir / "raw"
    game_log_dir = raw_dir / "game_logs"
    context_dir = raw_dir / "nhl_context"
    raw_manifest_path = raw_dir / "manifest.json"
    raw_manifest = _read_json(raw_manifest_path) or {}
    begin = _utc_now()
    result: dict = {
        "started_at_utc": begin,
        "force": bool(force),
        "money_puck_changed": False,
        "season_files_changed": False,
        "season_files_changed_list": [],
        "game_log_changed": False,
        "context_changed": False,
        "ran_build": False,
        "ran_model": False,
        "ran_team_analysis": False,
        "ran_playoffs": False,
        "messages": [],
    }
    remote_update: str | None = None
    work_db: Path | None = None
    source_files_changed = False
    try:
        downloader = PoliteDownloader(delay=delay, timeout=45.0)
        # 1) Check MoneyPuck update timestamp (small text request).
        update_url = _source_url_for_update_time(raw_manifest)
        if update_url:
            content, _headers = downloader.get(update_url, expect="text")
            validate_payload(content, "text")
            remote_update = content.decode("utf-8-sig", errors="replace").strip()
            known_update = str(raw_manifest.get("source_updated_at") or "").strip()
            if force or not known_update or remote_update != known_update:
                raw_manifest["source_updated_at"] = remote_update
                raw_manifest, season_changed, changed_seasons = (
                    refresh_current_season_summary(
                        raw_dir,
                        CURRENT_SEASON,
                        manifest=raw_manifest,
                        delay=delay,
                        timeout=120.0,
                    )
                )
                result["season_files_changed"] = bool(season_changed)
                result["season_files_changed_list"] = changed_seasons
                game_manifest, changed = refresh_current_game_log(
                    game_log_dir,
                    CURRENT_SEASON,
                    delay=delay,
                )
                result["game_log_changed"] = bool(changed)
                result["game_log_checked_at_utc"] = _utc_now()
                _write_json(game_log_dir / "manifest.json", game_manifest)
                result["money_puck_changed"] = bool(
                    force or season_changed or changed
                )
                update_bytes = (remote_update + "\n").encode("utf-8")
                _atomic_write(raw_dir / "update_date.txt", update_bytes)
                now = _utc_now()
                for entry in raw_manifest.get("files", []):
                    if entry.get("logical_name") == "update_date.txt":
                        entry["bytes"] = len(update_bytes)
                        entry["sha256"] = _sha256(update_bytes)
                        entry["downloaded_at_utc"] = now
                        entry["checked_at_utc"] = now
                        break
                raw_manifest["source_updated_at"] = remote_update
                raw_manifest["last_checked_at_utc"] = now
                _write_json(raw_manifest_path, raw_manifest)
                if season_changed:
                    result["messages"].append(
                        "Refreshed current-season MoneyPuck summary files ("
                        + ", ".join(changed_seasons)
                        + ")."
                    )
                if changed:
                    result["messages"].append(
                        "Refreshed current-season MoneyPuck game log."
                    )
                if not season_changed and not changed:
                    result["messages"].append(
                        "MoneyPuck timestamp changed but cached current-season files are unchanged."
                        if not force
                        else "Forced check: cached current-season MoneyPuck files unchanged."
                    )
                source_files_changed = bool(season_changed or changed)
            else:
                result["messages"].append("MoneyPuck update timestamp unchanged.")
        else:
            result["messages"].append("No MoneyPuck update_date entry in manifest; skipped game-log check.")

        # 2) Refresh current standings and injuries.
        if refresh_context:
            old_context = _read_context_manifest(context_dir)
            old_semantic = context_semantic_hashes(context_dir)
            was_valid = _context_manifest_valid(old_context, context_dir)
            context_manifest = download_nhl_context(
                context_dir, refresh=True, delay=delay
            )
            new_semantic = context_semantic_hashes(context_dir)
            result["context_changed"] = bool(
                force or not was_valid or old_semantic != new_semantic
            )
            result["context_manifest"] = context_manifest.get("downloaded_at_utc")
            if result["context_changed"]:
                result["messages"].append("NHL standings/injuries changed.")
            else:
                result["messages"].append("NHL standings/injuries unchanged.")
        else:
            result["messages"].append("Context refresh skipped.")

        should_build = bool(result["season_files_changed"])
        should_model = bool(force or result["money_puck_changed"])
        should_team = bool(should_build or should_model or result["context_changed"] or force)
        target_db = db_path
        if should_build:
            # Build + refit in a side database, then atomically swap it into
            # place at the end so the dashboard never sees missing tables.
            work_db = db_path.with_name(db_path.name + ".updating.tmp")
            for path in (work_db, Path(str(work_db) + "-wal"), Path(str(work_db) + "-shm")):
                if path.exists():
                    path.unlink()
            target_db = work_db
        elif source_files_changed and remote_update:
            _metadata_update(
                target_db,
                {
                    "source_updated_at": remote_update,
                    "downloaded_at_utc": raw_manifest.get("downloaded_at_utc") or "",
                },
            )
        if should_build:
            from .cli import run_build

            LOGGER.info(
                "Rebuilding base database after MoneyPuck current-season summary update"
            )
            run_build(
                SimpleNamespace(
                    data_dir=str(data_dir),
                    db=str(target_db),
                    refresh=False,
                    delay=delay,
                    nhl_delay=delay,
                    nhl_bios_delay=0.3,
                    report=None,
                )
            )
            result["ran_build"] = True
        if should_model:
            from .model_report import run_prediction_pipeline

            LOGGER.info("Running prediction pipeline after MoneyPuck update")
            model_summary = run_prediction_pipeline(
                target_db,
                data_dir,
                refresh_game_logs=False,
                delay=delay,
            )
            result["model_summary"] = {
                "current_rows": model_summary.get("current_rows"),
                "prospect_rows": model_summary.get("prospect_rows"),
            }
            result["ran_model"] = True
        if should_team:
            LOGGER.info("Running team analysis pipeline")
            result["team_summary"] = run_team_analysis_pipeline(
                target_db,
                data_dir,
                refresh_context=False,
                delay=delay,
            )
            result["ran_team_analysis"] = True
            LOGGER.info("Running playoff predictor pipeline")
            try:
                result["playoff_summary"] = run_playoff_pipeline(
                    target_db,
                    data_dir,
                    refresh_playoffs=False,
                    delay=delay,
                )
                result["ran_playoffs"] = True
            except Exception as exc:
                LOGGER.warning("Playoff predictor refresh failed: %s", exc)
                result["messages"].append(f"Playoff predictor refresh failed: {exc}")

        result["status"] = (
            "updated" if (should_build or should_model or should_team) else "unchanged"
        )
        result["finished_at_utc"] = _utc_now()
        metadata_updates = {
            "last_update_check_utc": result["finished_at_utc"],
            "last_data_pulled_utc": result["finished_at_utc"],
            "last_update_status": result["status"],
            "last_update_message": "; ".join(result["messages"]),
            "last_update_run_utc": result["finished_at_utc"]
            if (should_build or should_model or should_team)
            else "",
        }
        if remote_update:
            metadata_updates["source_updated_at"] = remote_update
        if raw_manifest.get("downloaded_at_utc"):
            metadata_updates["downloaded_at_utc"] = raw_manifest["downloaded_at_utc"]
        _metadata_update(target_db, metadata_updates)
        if work_db is not None:
            os.replace(work_db, db_path)
            result["database_swapped"] = True
        return result
    except Exception as exc:  # record and re-raise so callers can display the error
        message = f"{type(exc).__name__}: {exc}"
        LOGGER.exception("Update failed: %s", message)
        result["status"] = "error"
        result["error"] = message
        result["finished_at_utc"] = _utc_now()
        if work_db is not None:
            try:
                work_db.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            _metadata_update(
                db_path,
                {
                    "last_update_check_utc": result["finished_at_utc"],
                    "last_update_status": "error",
                    "last_update_message": message,
                },
            )
        except Exception:
            pass
        raise


class UpdateManager:
    """Thread-safe background update runner for the local dashboard."""

    def __init__(
        self,
        db_path: Path,
        data_dir: Path,
        *,
        interval_minutes: float = DEFAULT_UPDATE_INTERVAL_MINUTES,
        delay: float = 1.0,
    ) -> None:
        self.db_path = Path(db_path)
        self.data_dir = Path(data_dir)
        self.interval_minutes = max(1.0, float(interval_minutes))
        self.delay = delay
        self._lock = threading.Lock()
        self._status_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._status: dict = {
            "state": "idle",
            "running": False,
            "last_result": None,
            "error": None,
            "started_at_utc": None,
            "finished_at_utc": None,
            "interval_minutes": self.interval_minutes,
            "auto_started": False,
        }

    def start(self, *, initial_delay_seconds: float = 3.0) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        with self._status_lock:
            self._status["auto_started"] = True

        def _loop() -> None:
            if self._stop.wait(initial_delay_seconds):
                return
            while not self._stop.is_set():
                try:
                    self.check_now(force=False)
                except Exception as exc:  # pragma: no cover - runtime logging
                    LOGGER.warning("Background update check failed: %s", exc)
                if self._stop.wait(self.interval_minutes * 60.0):
                    break

        self._thread = threading.Thread(target=_loop, name="nhl-stat-tracker-updater", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        with self._status_lock:
            return dict(self._status)

    def trigger(self, *, force: bool = True) -> dict:
        """Start an update in a background thread; returns current status."""
        with self._status_lock:
            if self._status["running"]:
                return dict(self._status)
            self._status.update(
                {
                    "state": "running",
                    "running": True,
                    "error": None,
                    "started_at_utc": _utc_now(),
                    "finished_at_utc": None,
                }
            )
        threading.Thread(
            target=lambda: self.check_now(force=force),
            name="nhl-stat-tracker-manual-update",
            daemon=True,
        ).start()
        return self.status()

    def check_now(self, *, force: bool = False) -> dict:
        """Run a synchronous check/update. Returns status dict."""
        if not self._lock.acquire(blocking=False):
            return self.status()
        try:
            with self._status_lock:
                self._status.update(
                    {
                        "state": "running",
                        "running": True,
                        "error": None,
                        "started_at_utc": _utc_now(),
                        "finished_at_utc": None,
                    }
                )
            try:
                result = run_update(
                    self.db_path,
                    self.data_dir,
                    force=force,
                    delay=self.delay,
                    refresh_context=True,
                )
                with self._status_lock:
                    self._status.update(
                        {
                            "state": "idle",
                            "running": False,
                            "last_result": result,
                            "finished_at_utc": result.get("finished_at_utc"),
                            "error": None,
                        }
                    )
            except Exception as exc:
                with self._status_lock:
                    self._status.update(
                        {
                            "state": "error",
                            "running": False,
                            "error": str(exc),
                            "finished_at_utc": _utc_now(),
                        }
                    )
            return self.status()
        finally:
            self._lock.release()
