#!/usr/bin/env python3
"""A page for reading proposals before they are posted, in a browser on this machine.

    python3 scripts/review.py          # serve it, and print the address
    python3 scripts/review.py --open   # and open it

It shows each proposal set against the live Wikidata item: what would be added,
what is there already, the evidence, the open questions, the public edit
summaries, and the review code. It only reads. Nothing can be posted from it:
the person says yes in the chat, and `wd_apply.py --apply` posts as before.

Set CLAUDE_MODEL (or AI_MODEL) as for `wd_apply.py`: the model is named in the
edit summaries, which the review code covers.

The workspace may be private, so the server listens on this machine alone and
answers only to its own address.
"""
from __future__ import annotations

import argparse
import json
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import review_page
import workspace

KEEP = 20.0  # seconds a live entity is reused, so one page load reads each once


class Live:
    """Entities as they are now, read in batches and kept for a moment."""

    def __init__(self):
        self.held: dict[str, tuple[float, dict]] = {}
        self.lock = threading.Lock()
        self.named: dict[str, str] = {}

    def names(self, ids: set[str]) -> dict[str, str]:
        """Labels alone, kept for as long as the server runs: the list of proposals needs them on every page."""
        from wd_common import wbgetentities
        if wanted := sorted(ids - self.named.keys()):
            got = wbgetentities(wanted, props="labels", languages="en|mul")
            self.named.update({i: review_page.name_of(got, i) for i in wanted})
        return self.named

    def __call__(self, ids: list[str]) -> dict:
        from wd_common import wbgetentities
        with self.lock:
            now = time.monotonic()
            wanted = [i for i in ids if i not in self.held or now - self.held[i][0] > KEEP]
            if wanted:
                got = wbgetentities(wanted, props="labels|descriptions|aliases|claims|datatype", languages="en|mul")
                self.held.update({i: (now, got.get(i, {})) for i in wanted})
            return {i: self.held[i][1] for i in ids}


def titled(rows: list[dict], live) -> list[dict]:
    """The proposals with the names of what they are about; without the wiki, their slugs do."""
    about = {r["slug"]: review_page.subjects(json.loads(workspace.find_proposal(r["slug"]).read_text()))
             for r in rows if r["state"] != "unreadable"}
    try:
        names = live.names({i for ids in about.values() for i in ids if not i.startswith("=")})
    except (OSError, AttributeError):
        return rows
    return [{**r, "title": review_page.heading([i[1:] if i.startswith("=") else names[i] for i in about.get(r["slug"], [])])}
            for r in rows]


def handler(live) -> type[BaseHTTPRequestHandler]:
    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}"):
                return self.answer(403, "This page answers only to its own address.")
            path = unquote(urlsplit(self.path).path)
            rows = workspace.survey()
            if path == "/":
                first = next((r["slug"] for r in rows if r["state"] in ("partial", "draft")), rows[0]["slug"] if rows else None)
                if not first:
                    return self.answer(200, "No proposals yet.")
                self.send_response(302)
                self.send_header("Location", f"/p/{first}")
                return self.end_headers()
            kind, _, slug = path.lstrip("/").partition("/")
            row = next((r for r in rows if r["slug"] == slug), None)
            if kind not in ("p", "code") or row is None:
                return self.answer(404, "No such proposal.")
            if row["state"] == "unreadable":
                return self.answer(200, f"{slug}.json cannot be read: {row['error']}")
            proposal = json.loads(workspace.find_proposal(slug).read_text())
            if kind == "code":
                return self.answer(200, review_page.code_safe(proposal))
            nonce = secrets.token_urlsafe(16)
            return self.answer(200, review_page.page(proposal, live, titled(rows, live), nonce), nonce)

        def answer(self, status: int, text: str, nonce: str = ""):
            data = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", f"text/{'html' if nonce else 'plain'}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
                             "frame-ancestors 'none'" + (f"; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'" if nonce else ""))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    return Page


def serve(port: int, live=None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), handler(live or Live()))


def main() -> int:
    ap = argparse.ArgumentParser(description="Read proposals in the browser before they are posted.")
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--open", action="store_true", help="open it in the browser")
    args = ap.parse_args()
    socket.setdefaulttimeout(20)
    try:
        server = serve(args.port)
    except OSError as e:
        print(f"review: port {args.port} is not free ({e.strerror}); it may be running already. --port N picks another",
              file=sys.stderr)
        return 1
    url = f"http://localhost:{args.port}/"
    print(f"Review page: {url}  (Ctrl-C stops it)", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
