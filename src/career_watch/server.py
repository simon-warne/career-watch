"""uv run career-watch open: the page with a like and a dislike button on every row.

Only this Mac can reach it (127.0.0.1). A vote is taken only from the page itself: the address the
browser asked for, the page it comes from and a secret made at every start all have to match, so
another site that is open in the browser can neither read the list nor vote.
"""

import json
import secrets
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from career_watch.page import policy, render
from career_watch.run import count_shown, saved_list, take_ticks, write
from career_watch.store import Store
from career_watch.votes import VOTES, Votes, suggestions

PORT = 8737
MOST = 1000  # bytes in a vote


def make_server(cfg: dict, data: Path, output: Path, port: int = PORT) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.desk = Desk(cfg, data, output)
    server.token = secrets.token_urlsafe(32)
    return server


class Desk:
    """The saved list with the votes on it, read again when a run or a day has changed it."""

    def __init__(self, cfg: dict, data: Path, output: Path):
        self.cfg, self.data, self.output = cfg, data, output
        self.lock = threading.Lock()
        self.key = None
        self.list = None
        self.store = None

    def _read(self):
        """Call with the lock held."""
        path = self.data / "openings.json"
        votes = Votes(self.data / "votes.json")
        key = (path.stat().st_mtime_ns, date.today()) if path.exists() else None
        if key is None or key != self.key:
            self.store = Store.load(path)
            self.list = saved_list(self.store, self.cfg, date.today(), votes)
            self.key = key
        rows, sources, read = self.list
        ticks = take_ticks(self.cfg, self.store, votes, date.today(), self.output)
        votes.apply(rows, date.today())
        count_shown(rows, sources, self.cfg)
        if ticks:
            write(self.output, rows, sources, self.cfg, date.today(), read, votes)
        return rows, sources, read, votes

    def html(self, token: str) -> str:
        with self.lock:
            rows, sources, read, votes = self._read()
            tips = suggestions(votes, self.cfg)
            more = {"read": read, "gone": votes.gone(rows), "tips": tips, "token": token}
            return render(rows, sources, self.cfg, date.today(), **more)

    def vote(self, id_: str, vote: str | None) -> bool:
        with self.lock:
            rows, sources, read, votes = self._read()
            row = next((r for r in rows if r.id == id_), None)
            if row:
                votes.set(row, vote, date.today())
            elif id_ in votes.all and vote is None:
                votes.forget(id_)
            else:
                return False
            votes.apply(rows, date.today())
            count_shown(rows, sources, self.cfg)
            write(self.output, rows, sources, self.cfg, date.today(), read, votes)
            return True


class Handler(BaseHTTPRequestHandler):
    server_version = "career-watch"
    sys_version = ""
    timeout = 10

    def _asked_here(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _from_the_page(self) -> bool:
        token = self.headers.get("X-Vote-Token", "")
        return (
            self.headers.get("Origin") == f"http://{self.headers.get('Host')}"
            and self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin"
            and secrets.compare_digest(token.encode(), self.server.token.encode())
        )

    def do_GET(self) -> None:
        if not self._asked_here():
            return self._answer(403, "This page is only for this Mac.")
        if self.path != "/":
            return self._answer(404, "Not here.")
        try:
            page = self.server.desk.html(self.server.token)
        except (ValueError, OSError) as e:  # a votes.json that somebody has edited, for example
            return self._answer(500, str(e))
        self._answer(200, page, "text/html")

    def do_POST(self) -> None:
        if not (self._asked_here() and self._from_the_page()):
            return self._answer(403, "Votes are only taken from the page itself.")
        if self.path != "/vote":
            return self._answer(404, "Not here.")
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._answer(415, "A vote is JSON.")
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MOST:
            return self._answer(413, "Too long for a vote.")
        try:
            asked = json.loads(self.rfile.read(int(length)))
            id_, vote = asked["id"], asked["vote"]
        except ValueError, KeyError, TypeError:
            return self._answer(400, "A vote has an id and a vote.")
        if not isinstance(id_, str) or vote not in (*VOTES, None):
            return self._answer(400, "A vote is like, dislike or null.")
        try:
            saved = self.server.desk.vote(id_, vote)
        except (ValueError, OSError) as e:
            return self._answer(500, str(e))
        if not saved:
            return self._answer(404, "That opening isn't on the list.")
        self._answer(200, "saved")

    def _answer(self, status: int, text: str, kind: str = "text/plain") -> None:
        body = text.encode()
        self.send_response(status)
        if status != 200:
            self.close_connection = True  # what was sent along may not have been read
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", f"{policy(True)}; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass
