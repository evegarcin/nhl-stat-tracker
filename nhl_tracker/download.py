"""Polite, cached downloads for MoneyPuck's linked data files.

MoneyPuck asks users not to scrape unlinked pages and blocks aggressive
traffic. This module therefore:
  * downloads only links discovered on data.htm,
  * caches every file and verifies hashes before reusing it (repeat builds make
    zero network requests),
  * waits between requests, honours Retry-After, and retries with backoff,
  * rejects HTML "soft block" pages that arrive with a 200 status.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

from .sources import LANDING_URL, SourceFile, discover_sources

LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 1
USER_AGENT = (
    "nhl-stat-tracker/0.2 (personal, non-commercial research; "
    "polite cached downloader for linked MoneyPuck files)"
)
RETRYABLE_STATUS = {429, 403, 502, 503, 504}


class DownloadError(RuntimeError):
    """A file could not be downloaded or failed content validation."""


class PayloadError(ValueError):
    """A response did not contain the expected data type."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def validate_payload(
    content: bytes, expect: str, required_columns: tuple[str, ...] = ()
) -> str | None:
    """Validate downloaded bytes. Returns the zip member name for zip files.

    Raises PayloadError for empty, truncated, HTML-block, or wrong-schema data.
    """
    if not content:
        raise PayloadError("empty response")

    if expect == "pdf":
        if not content.lstrip().startswith(b"%PDF"):
            raise PayloadError("response is not a PDF document")
        return None

    if expect == "image":
        head = content[:16]
        if not (
            head.startswith(b"\x89PNG\r\n\x1a\n")
            or head.startswith(b"\xff\xd8\xff")
            or head.startswith(b"GIF87a")
            or head.startswith(b"GIF89a")
            or (head[:4] == b"RIFF" and content[8:12] == b"WEBP")
        ):
            raise PayloadError("response is not a valid image")
        return None

    if expect == "zip":
        buffer = io.BytesIO(content)
        if not zipfile.is_zipfile(buffer):
            raise PayloadError("response is not a valid zip archive")
        with zipfile.ZipFile(buffer) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise PayloadError(f"expected one CSV in zip, found {len(names)}")
            bad = archive.testzip()
            if bad is not None:
                raise PayloadError(f"corrupt zip member: {bad}")
            return names[0]

    if expect == "html":
        head = content[:30000].decode("utf-8", errors="replace").lower()
        if "<html" not in head and "<!doctype html" not in head:
            raise PayloadError("response does not look like an HTML page")
        return None

    # CSV and text responses: catch HTML pages (including soft blocks served as 200).
    head = content[:2048].lstrip().lower()
    if (
        head.startswith(b"<!doctype")
        or head.startswith(b"<html")
        or b"<html" in head
        or b"data_license" in head
    ):
        raise PayloadError(
            "server returned an HTML page instead of data "
            "(likely rate limiting or a soft block)"
        )

    if expect == "text":
        text = content.decode("utf-8-sig", errors="replace").strip()
        if not text:
            raise PayloadError("empty text response")
        return None

    if expect == "json":
        stripped = content.lstrip()
        if not stripped or stripped[:1] not in (b"{", b"["):
            raise PayloadError("response is not a JSON object or array")
        try:
            json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PayloadError(f"invalid JSON response: {exc}") from exc
        return None

    if expect == "csv":
        sample = content[:32768].decode("utf-8-sig", errors="replace")
        first_line = next((line for line in sample.splitlines() if line.strip()), "")
        if not first_line:
            raise PayloadError("CSV response has no header row")
        try:
            columns = next(csv.reader([first_line]))
        except (csv.Error, StopIteration) as exc:
            raise PayloadError(f"could not parse CSV header: {exc}") from exc
        missing = [c for c in required_columns if c not in columns]
        if missing:
            raise PayloadError(
                f"CSV is missing required columns {missing}; first columns: {columns[:8]}"
            )
        return None

    raise ValueError(f"unknown expected payload type: {expect}")


class PoliteDownloader:
    """Small requests wrapper with throttling, retries, and payload checks."""

    def __init__(
        self,
        *,
        delay: float = 2.0,
        timeout: float = 120.0,
        max_retries: int = 4,
        backoff: float = 4.0,
        session: requests.Session | None = None,
        user_agent: str | None = None,
        sleep=time.sleep,
        clock=time.monotonic,
    ) -> None:
        self.delay = max(0.0, delay)
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": user_agent or USER_AGENT})
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None

    def _throttle(self) -> None:
        if self._last_request_at is None:
            return
        remaining = self.delay - (self._clock() - self._last_request_at)
        if remaining > 0:
            self._sleep(remaining)

    def _backoff_for(self, attempt: int, response: requests.Response | None) -> float:
        retry_after = None
        if response is not None:
            value = response.headers.get("Retry-After")
            if value and value.strip().isdigit():
                retry_after = float(value.strip())
        backoff = self.backoff * (2**attempt)
        wait = max(backoff, retry_after or 0.0)
        return min(wait, 120.0)

    def get(
        self, url: str, *, expect: str, required_columns: tuple[str, ...] = ()
    ) -> tuple[bytes, dict[str, str]]:
        accept = {
            "zip": "application/zip, application/octet-stream",
            "pdf": "application/pdf, application/octet-stream",
            "html": "text/html,application/xhtml+xml",
            "csv": "text/csv, text/plain, */*",
            "text": "text/plain, */*",
            "json": "application/json, */*",
        }.get(expect, "*/*")

        last_error = "unknown error"
        for attempt in range(self.max_retries + 1):
            self._throttle()
            response: requests.Response | None = None
            try:
                response = self.session.get(
                    url,
                    headers={"Accept": accept},
                    timeout=self.timeout,
                )
                self._last_request_at = self._clock()
            except requests.RequestException as exc:
                self._last_request_at = self._clock()
                last_error = f"{type(exc).__name__}: {exc}"
                LOGGER.warning("Request error for %s: %s", url, last_error)
            else:
                if response.status_code in RETRYABLE_STATUS:
                    last_error = f"HTTP {response.status_code}"
                    LOGGER.warning("HTTP %s for %s", response.status_code, url)
                elif response.status_code >= 400:
                    raise DownloadError(
                        f"HTTP {response.status_code} for {url} (not retrying)"
                    )
                else:
                    try:
                        zip_member = validate_payload(
                            response.content, expect, required_columns
                        )
                    except PayloadError as exc:
                        last_error = str(exc)
                        LOGGER.warning("Invalid payload from %s: %s", url, last_error)
                    else:
                        headers = {
                            "content_type": response.headers.get("Content-Type"),
                            "last_modified": response.headers.get("Last-Modified"),
                            "zip_member": zip_member,
                        }
                        return response.content, headers

            if attempt < self.max_retries:
                wait = self._backoff_for(attempt, response)
                LOGGER.info("Waiting %.1fs before retrying %s", wait, url)
                self._sleep(wait)

        raise DownloadError(
            f"Could not download usable data from {url} after "
            f"{self.max_retries + 1} attempts: {last_error}"
        )


def _entry_from_bytes(
    source: SourceFile,
    content: bytes,
    raw_path: str,
    headers: dict[str, str | None],
    downloaded_at: str,
) -> dict:
    return {
        "logical_name": source.logical_name,
        "kind": source.kind,
        "role": source.role,
        "url": source.url,
        "raw_path": raw_path,
        "seasons": list(source.seasons),
        "coverage": list(source.coverage) if source.coverage else None,
        "expect": source.expect,
        "required_columns": list(source.required_columns),
        "bytes": len(content),
        "sha256": _sha256(content),
        "content_type": headers.get("content_type"),
        "last_modified": headers.get("last_modified"),
        "zip_member": headers.get("zip_member"),
        "downloaded_at_utc": downloaded_at,
    }


def _manifest_is_valid(manifest: dict, raw_dir: Path) -> bool:
    try:
        if manifest.get("schema_version") != SCHEMA_VERSION:
            return False
        seasons = manifest["seasons"]
        if not seasons or len(manifest["files"]) < 5:
            return False
        for entry in manifest["files"]:
            path = raw_dir / entry["raw_path"]
            if not path.is_file():
                LOGGER.info("Cached file missing: %s", path)
                return False
            content = path.read_bytes()
            if len(content) != entry["bytes"] or _sha256(content) != entry["sha256"]:
                LOGGER.info("Cached file changed on disk: %s", path)
                return False
            validate_payload(
                content,
                entry["expect"],
                tuple(entry.get("required_columns", ())),
            )
        return True
    except (KeyError, OSError, PayloadError, TypeError, ValueError) as exc:
        LOGGER.info("Cached manifest is not usable: %s", exc)
        return False


def _existing_file_is_good(path: Path, source: SourceFile) -> bool:
    if not path.is_file():
        return False
    try:
        validate_payload(
            path.read_bytes(), source.expect, tuple(source.required_columns)
        )
        return True
    except (OSError, PayloadError):
        return False


def _read_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def refresh_current_season_summary(
    raw_dir: Path,
    season: int,
    *,
    manifest: dict | None = None,
    delay: float = 1.0,
    timeout: float = 120.0,
    max_retries: int = 4,
    session: requests.Session | None = None,
    sleep=time.sleep,
) -> tuple[dict, bool, list[str]]:
    """Re-download the current season's four MoneyPuck summary CSVs.

    Historical bundles are left untouched. Each file is validated against its
    manifest columns and written only when its SHA-256 changes. Returns
    ``(manifest, changed, changed_logical_names)``.
    """
    raw_dir = Path(raw_dir)
    manifest_path = raw_dir / "manifest.json"
    if manifest is None:
        manifest = _read_manifest(manifest_path) or {}
    season = int(season)
    files = list(manifest.get("files", []))
    season_names = {
        "skaters": f"seasons/{season}/skaters.csv",
        "goalies": f"seasons/{season}/goalies.csv",
        "lines": f"seasons/{season}/lines.csv",
        "teams": f"seasons/{season}/teams.csv",
    }
    targets = [
        entry
        for entry in files
        if (
            entry.get("role") == "season_file"
            and entry.get("logical_name") in season_names.values()
        )
        or entry.get("logical_name") == "bios.csv"
    ]
    if not targets:
        raise DownloadError(
            f"No cached MoneyPuck season summary files for {season}; run `python -m nhl_tracker build` first"
        )
    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        sleep=sleep,
    )
    updated_by_name: dict[str, dict] = {}
    changed_names: list[str] = []
    now = _utc_now()
    for entry in targets:
        logical_name = entry.get("logical_name")
        kind = entry.get("kind")
        url = entry.get("url")
        if not url:
            raise DownloadError(f"Missing download URL for raw file {logical_name}")
        required = tuple(entry.get("required_columns") or ())
        content, headers = downloader.get(url, expect="csv", required_columns=required)
        new_sha = _sha256(content)
        changed = new_sha != entry.get("sha256")
        if changed:
            _atomic_write(raw_dir / entry["raw_path"], content)
            changed_names.append(logical_name)
            LOGGER.info(
                "Refreshed MoneyPuck %s (%s)", logical_name, kind or "season file"
            )
        updated = {
            **entry,
            "bytes": len(content),
            "sha256": new_sha,
            "content_type": headers.get("content_type") or headers.get("Content-Type"),
            "last_modified": headers.get("last_modified") or headers.get("Last-Modified"),
            "downloaded_at_utc": now if changed else entry.get("downloaded_at_utc"),
            "checked_at_utc": now,
        }
        updated_by_name[logical_name] = updated

    new_manifest = {
        **manifest,
        "files": [updated_by_name.get(entry.get("logical_name"), entry) for entry in files],
        "last_summary_check_utc": now,
    }
    if changed_names:
        new_manifest["downloaded_at_utc"] = now
        new_manifest["last_summary_refresh_utc"] = now
    _atomic_write(
        manifest_path, (json.dumps(new_manifest, indent=2) + "\n").encode("utf-8")
    )
    return new_manifest, bool(changed_names), changed_names


def download_all(
    raw_dir: Path,
    *,
    refresh: bool = False,
    delay: float = 2.0,
    timeout: float = 120.0,
    max_retries: int = 4,
    session: requests.Session | None = None,
    sleep=time.sleep,
    clock=time.monotonic,
) -> dict:
    """Ensure every planned raw file is cached locally and return the manifest.

    If a verified manifest and all its files are already present, no network
    requests are made. Pass ``refresh=True`` to re-fetch everything.
    """
    raw_dir = Path(raw_dir)
    manifest_path = raw_dir / "manifest.json"
    old_manifest = _read_manifest(manifest_path)

    if not refresh and old_manifest and _manifest_is_valid(old_manifest, raw_dir):
        LOGGER.info("Using cached raw data in %s (no network requests)", raw_dir)
        return old_manifest

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        sleep=sleep,
        clock=clock,
    )
    old_by_name = {
        entry.get("logical_name"): entry
        for entry in (old_manifest or {}).get("files", [])
        if isinstance(entry, dict)
    }
    warnings: list[str] = []

    LOGGER.info("Fetching MoneyPuck download page: %s", LANDING_URL)
    page_bytes, page_headers = downloader.get(LANDING_URL, expect="html")
    if b"moneypuck" not in page_bytes[:50000].lower():
        raise DownloadError("MoneyPuck landing page did not mention MoneyPuck")
    page_path = raw_dir / "data.htm"
    _atomic_write(page_path, page_bytes)
    landing_source = SourceFile(
        logical_name="data.htm",
        kind="landing_page",
        role="source_page",
        url=LANDING_URL,
        expect="html",
    )
    entries: list[dict] = [
        _entry_from_bytes(
            landing_source,
            page_bytes,
            "data.htm",
            page_headers,
            _utc_now(),
        )
    ]

    plan = discover_sources(page_bytes.decode("utf-8", errors="replace"), LANDING_URL)
    for source in plan["files"]:
        path = raw_dir / source.logical_name
        rel_path = Path(source.logical_name).as_posix()
        previous = old_by_name.get(source.logical_name)

        if not refresh and _existing_file_is_good(path, source) and previous:
            LOGGER.info("Using cached %s", rel_path)
            content = path.read_bytes()
            entries.append(
                {
                    **previous,
                    "logical_name": source.logical_name,
                    "kind": source.kind,
                    "role": source.role,
                    "url": source.url,
                    "raw_path": rel_path,
                    "seasons": list(source.seasons),
                    "coverage": list(source.coverage) if source.coverage else None,
                    "expect": source.expect,
                    "required_columns": list(source.required_columns),
                    "bytes": len(content),
                    "sha256": _sha256(content),
                }
            )
            continue

        LOGGER.info("Downloading %s", rel_path)
        try:
            content, headers = downloader.get(
                source.url,
                expect=source.expect,
                required_columns=source.required_columns,
            )
        except DownloadError as exc:
            if source.optional:
                message = f"Optional file {rel_path} unavailable: {exc}"
                LOGGER.warning(message)
                warnings.append(message)
                continue
            raise

        _atomic_write(path, content)
        entries.append(
            _entry_from_bytes(source, content, rel_path, headers, _utc_now())
        )

    source_updated_at = None
    for entry in entries:
        if entry["logical_name"] == "update_date.txt":
            try:
                source_updated_at = (
                    (raw_dir / entry["raw_path"]).read_text().strip() or None
                )
            except OSError:
                source_updated_at = None

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "source_name": "MoneyPuck.com",
        "source_url": LANDING_URL,
        "source_updated_at": source_updated_at,
        "downloaded_at_utc": _utc_now(),
        "seasons": plan["seasons"],
        "files": entries,
        "warnings": warnings,
    }
    _atomic_write(
        manifest_path,
        (json.dumps(manifest, indent=2) + "\n").encode("utf-8"),
    )
    LOGGER.info("Saved download manifest to %s", manifest_path)
    return manifest
