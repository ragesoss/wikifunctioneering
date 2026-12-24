#!/usr/bin/env python3
"""The workspace: where a person's own work lives, apart from the harness.

This repository is the harness, the same for everyone who uses it. What one
person makes with it (their edit proposals and what became of them, their
function specs, their session notes) goes in a workspace: a folder with its
own git repository, private if they like, which the harness never tracks.

It is `workspace/` at the top of this repository (gitignored), or wherever
WF_WORKSPACE says, in the environment or in .env:

    proposals/      one JSON file per proposal (docs/wikidata-edit-proposals.md)
    zobjects/       function, composition and tester specs
    session-notes/  dated notes

Usage:
    python3 scripts/workspace.py          # where it is, and each proposal's state
    python3 scripts/workspace.py init     # make it, as a git repository of its own
    python3 scripts/workspace.py --json   # the same as data
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from config import _read_env

REPO = Path(__file__).resolve().parent.parent
FOLDERS = ("proposals", "zobjects", "session-notes")
README = """# Workspace

My own work with the wikifunctioneering harness: proposals and what became of
them, function specs, session notes. Kept apart from the harness, which is
shared. Never put credentials here; they belong in the harness's `.env`.
"""


def root() -> Path:
    given = os.environ.get("WF_WORKSPACE") or _read_env("WF_WORKSPACE")
    return Path(given).expanduser().resolve() if given else REPO / "workspace"


def proposals_dir() -> Path:
    return root() / "proposals"


def find_proposal(arg: str) -> Path:
    """A proposal by its path, or by its slug: the workspace's, else a shipped example's."""
    if Path(arg).is_file():
        return Path(arg)
    folders = (proposals_dir(), REPO / "proposals" / "examples")
    for folder in folders:
        if (folder / f"{arg}.json").is_file():
            return folder / f"{arg}.json"
    raise FileNotFoundError(f"No proposal {arg!r} in {folders[0]} (nor among the examples)")


def find_spec(arg: str) -> Path:
    """A spec a proposal names: from the workspace, else from the harness's own."""
    for base in (root(), REPO):
        if (base / arg).is_file():
            return base / arg
    raise FileNotFoundError(f"No spec {arg!r} in {root()}")


def state(proposal: dict) -> str:
    """`partial` when a post began and did not finish, whatever the file's status says."""
    if proposal.get("posting"):
        return "partial"
    return proposal.get("status") or "draft"


def survey() -> list[dict]:
    rows = []
    for path in sorted(proposals_dir().glob("*.json")):
        try:
            p = json.loads(path.read_text())
            rows.append({"slug": path.stem, "state": state(p), "ops": len(p.get("ops") or []),
                         "posted_at": (p.get("posted") or {}).get("posted_at"), "topic": p.get("topic")})
        except (ValueError, AttributeError) as e:
            rows.append({"slug": path.stem, "state": "unreadable", "ops": 0, "error": str(e)})
    return rows


def init() -> Path:
    """Make the workspace where it is missing. Nothing already there is changed, and no remote is added."""
    top = root()
    for name in FOLDERS:
        (top / name).mkdir(parents=True, exist_ok=True)
        if not any((top / name).iterdir()):
            (top / name / ".gitkeep").touch()
    if not (top / "README.md").exists():
        (top / "README.md").write_text(README)
    if not (top / ".gitignore").exists():
        (top / ".gitignore").write_text(".env\n*.tmp\n")
    if not (top / ".git").exists():
        subprocess.run(["git", "init", "-q", "-b", "main", str(top)], check=True)
    return top


def main() -> int:
    ap = argparse.ArgumentParser(description="Where your own work lives, apart from the harness.")
    ap.add_argument("command", nargs="?", choices=("status", "init"), default="status")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.command == "init":
        print(f"workspace: {init()}")
        return 0
    if not root().is_dir():
        print(f"No workspace at {root()}. Make one: python3 scripts/workspace.py init", file=sys.stderr)
        return 1
    rows = survey()
    if args.json:
        print(json.dumps({"root": str(root()), "proposals": rows}, indent=2))
        return 0
    print(f"workspace: {root()}")
    for r in rows:
        print(f"  {r['state']:<11}{r['slug']}" + (f"  ({r['posted_at'][:10]})" if r.get("posted_at") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
