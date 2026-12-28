"""Refreshes one league in its own process, so heavy maths never slows down page requests.

Run by the server; also usable by hand: python -m app.worker nba [--retrain] [--force]
"""
import argparse
import json
import logging
import os
import subprocess
import sys
import threading

MARK = "@@state "
_lock = threading.Lock()  # one league at a time keeps memory flat and respects source rate limits


def refresh(lid: str, *, retrain=False, force=False):
    """Called in the server: run the worker and mirror its progress."""
    from .config import ROOT
    from .core import engine as eng
    with _lock:
        cmd = [sys.executable, "-m", "app.worker", lid, *(["--retrain"] if retrain else []), *(["--force"] if force else [])]
        p = subprocess.Popen(cmd, cwd=ROOT / "backend", stdout=subprocess.PIPE, text=True)
        for line in p.stdout:
            if line.startswith(MARK):
                eng.state[lid] = json.loads(line[len(MARK):])
        if p.wait() and eng.state.get(lid, {}).get("step") != "error":
            eng._set(lid, "error", note=f"The refresh stopped unexpectedly (exit code {p.returncode})")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("league")
    a.add_argument("--retrain", action="store_true")
    a.add_argument("--force", action="store_true")
    a = a.parse_args()
    if hasattr(os, "nice"):
        os.nice(10)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from .core import engine as eng
    from .core import registry
    from .db import init_db
    init_db()
    registry.load_all()
    eng.listener = lambda st: print(MARK + json.dumps(st), flush=True)
    try:
        eng.run(a.league, retrain=a.retrain, force=a.force)
    except Exception:  # logged and reported through the state line
        sys.exit(1)


if __name__ == "__main__":
    main()
