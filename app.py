"""Run the local Puck Lab dashboard.

Usage:
    python app.py                 # http://127.0.0.1:5000
    python app.py --port 8080     # custom port
    python -m nhl_tracker serve   # equivalent CLI entry point
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from nhl_tracker.web import create_app


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local Puck Lab NHL dashboard.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1; local only).")
    parser.add_argument("--port", type=int, default=5000, help="Bind port (default: 5000).")
    parser.add_argument("--db", default=None, help="Optional SQLite path (default: data/nhl.db).")
    parser.add_argument("--debug", action="store_true", help="Run Flask in debug mode.")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    db_path = Path(args.db) if args.db else Path(os.environ.get("NHL_DB_PATH") or (root / "data" / "nhl.db"))
    if not db_path.is_file():
        print(f"Database not found: {db_path}\nRun `python -m nhl_tracker build` and `python -m nhl_tracker model` first.")
        return 1
    app = create_app(db_path=db_path, root_dir=root)
    print(f"Puck Lab running at http://{args.host}:{args.port} (db: {db_path})")
    app.run(host=args.host, port=args.port, debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
