"""What stands between a proposal and a live wiki: the review code and the journal.

**The review code.** A dry run prints a short code made from everything it
showed: the proposal, every spec it names, and the AI disclosure line. A post
must be given that code (`--reviewed CODE`) and is refused when it no longer
matches, so what goes live is what the person read, not a later edit of it.

**The journal.** A post is several edits, and it can stop between any two.
Each edit is written to the proposal file before it is sent and again when it
is answered, under `posting`. A post that stopped is taken up with `--resume`:
edits that landed are skipped and the ids they made are kept. An edit that was
sent and never answered may or may not be live, so nothing guesses: the person
looks at their contributions and says (`--unanswered landed:ID` or `lost`).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path

# What a post itself writes to the file; everything else is what was reviewed.
OWN_KEYS = ("status", "posting", "posted")


class Refused(RuntimeError):
    """Nothing was sent."""


def person_only(env=os.environ) -> None:
    """Refuse to write from inside Codex. Claude Code asks the person before each writing command
    (.claude/settings.json); Codex's rules match only how a command begins, so they cannot ask on `--apply`. There
    the person runs the command, in a terminal of their own."""
    if env.get("CODEX_THREAD_ID") or env.get("CODEX_SESSION_ID"):
        raise Refused("this is a Codex shell, and here the person posts: give them this command to run in their own "
                      "terminal")


def review_code(proposal: dict, specs: dict[str, str], disclosure: str) -> str:
    shown = {"proposal": {k: v for k, v in proposal.items() if k not in OWN_KEYS},
             "specs": specs, "disclosure": disclosure}
    text = json.dumps(shown, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def check(proposal: dict, code: str, given: str | None, resume: bool) -> None:
    """Refuse a post that was not reviewed, was changed since, was made already, or stopped partway."""
    if proposal.get("status") == "posted" or proposal.get("posted"):
        raise Refused("already posted; a further change is a new proposal")
    if not given:
        raise Refused("run it without --apply, have the person read it, then post with --reviewed CODE")
    if given != code:
        raise Refused(f"the review code is now {code}, not {given}: the proposal, a spec or the disclosure line "
                      "changed since it was read. Show it again")
    if proposal.get("posting") and not resume:
        raise Refused("an earlier post stopped partway; take it up with --resume")
    if resume and not proposal.get("posting"):
        raise Refused("nothing to resume: no post of it has begun")


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class Journal:
    """The record of one post, saved to the proposal's file at every step."""

    def __init__(self, proposal: dict, path: Path, code: str):
        self.proposal, self.path = proposal, Path(path)
        self.data = proposal.setdefault("posting", {"started_at": now(), "reviewed": code, "ops": {}, "env": {}})
        self.env: dict[str, str] = self.data["env"]

    def save(self) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.proposal, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, self.path)

    def unanswered(self) -> int | None:
        return next((int(n) for n, r in self.data["ops"].items() if r["state"] == "sent"), None)

    def settle(self, n: int, answer: str, placeholder: str | None) -> None:
        """The person's word on an edit that was sent and never answered."""
        what, _, made = answer.partition(":")
        if what == "lost":
            del self.data["ops"][str(n)]
        elif what == "landed" and (made or not placeholder):
            self.data["ops"][str(n)] = {"state": "done", "result": {"confirmed_by_hand": made or True}}
            if placeholder:
                self.env[placeholder] = made
        else:
            raise Refused("--unanswered takes `lost`, or `landed:ID` with the id the edit made")
        self.save()

    def done(self, n: int) -> bool:
        return self.data["ops"].get(str(n), {}).get("state") == "done"

    def sent(self, n: int) -> None:
        self.data["ops"][str(n)] = {"state": "sent", "at": now()}
        self.save()

    def failed(self, n: int, error) -> None:
        """The wiki answered that it did not take the edit, so a resume sends it again."""
        self.data["ops"][str(n)] = {"state": "failed", "error": error}
        self.save()

    def finish(self, n: int, result: dict, placeholder: str | None = None, made: str | None = None) -> None:
        self.data["ops"][str(n)] = {"state": "done", "result": result}
        if placeholder and made:
            self.env[placeholder] = made
        self.save()

    def close(self) -> None:
        results = [r["result"] for _, r in sorted(self.data["ops"].items(), key=lambda kv: int(kv[0]))]
        self.proposal["posted"] = {"posted_at": now(), "reviewed": self.data["reviewed"], "ops": results,
                                   "placeholder_env": dict(self.env)}
        self.proposal["status"] = "posted"
        del self.proposal["posting"]
        self.save()
