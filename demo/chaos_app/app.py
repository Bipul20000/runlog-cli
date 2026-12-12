"""Demo chaos_app: simulates a multi-process app that can be broken on purpose."""

from __future__ import annotations

import argparse
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description="Chaos app demo for Blackbox")
    parser.add_argument(
        "--break",
        dest="mode",
        choices=["none", "db", "crash", "errors", "silent"],
        default="none",
        help="Failure mode to simulate",
    )
    args = parser.parse_args()

    print("db-sim: starting postgres simulator on 127.0.0.1:5432", flush=True)
    time.sleep(0.1)
    print("api: listening on http://127.0.0.1:8000", flush=True)
    print("worker: connected to queue", flush=True)

    if args.mode == "db":
        print("FATAL db-sim: connection to server on 5432 refused", file=sys.stderr, flush=True)
        time.sleep(0.05)
        for _ in range(6):
            print("ERROR api: ECONNREFUSED 127.0.0.1:5432", file=sys.stderr, flush=True)
        return 1
    if args.mode == "crash":
        print("ERROR api: unhandled panic: nil pointer dereference", file=sys.stderr, flush=True)
        return 2
    if args.mode == "errors":
        for i in range(8):
            print(f"ERROR worker: failed to process job #{i}", file=sys.stderr, flush=True)
        return 1
    if args.mode == "silent":
        time.sleep(0.2)
        return 0

    print("api: GET /health -> 200 OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
