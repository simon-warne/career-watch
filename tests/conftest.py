import gzip
import http.client
import json
import re
import threading
from datetime import date
from pathlib import Path

import pytest
import yaml

from career_watch import run
from career_watch.config import load_config
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.server import make_server
from career_watch.store import Store
from career_watch.votes import Votes

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture
def saved():
    """The text of a saved real page."""

    def read(name: str) -> str:
        if not FIXTURES.exists():
            pytest.skip("no saved pages here: scripts/save_fixtures.py makes them")
        path = FIXTURES / name
        if path.exists():
            return path.read_text()
        return gzip.decompress((FIXTURES / f"{name}.gz").read_bytes()).decode()

    return read


@pytest.fixture
def specs() -> dict:
    """The sources in config.yaml, by name."""
    config = yaml.safe_load((ROOT / "config.yaml").read_text())
    return {s["name"]: s for s in config["sources"]}


@pytest.fixture
def site(tmp_path):
    """A running server over two saved openings."""
    cfg = load_config("config.yaml", "my.example.yaml")
    data, output = tmp_path / "data", tmp_path / "output"
    found = [
        Opening(t, "Acme", f"https://acme.se/{n}", "Acme", field="tech_ai", places=["Stockholm"])
        for n, t in enumerate(("AI Intern", "ML Intern"))
    ]
    store = Store.load(data / "openings.json")
    status = {"Acme": SourceStatus("Acme", read=2)}
    run.update({"Acme": found}, status, store, cfg, date.today(), Votes(data / "votes.json"))
    store.save()
    server = make_server(cfg, data, output, port=0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield Site(server, data, output, store)
    server.shutdown()
    server.server_close()


class Site:
    def __init__(self, server, data, output, store):
        self.server, self.data, self.output = server, data, output
        self.port = server.server_address[1]
        self.host = f"127.0.0.1:{self.port}"
        self.ids = list(store.openings)

    def ask(self, method, path="/", body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        answer = connection.getresponse()
        text = answer.read().decode()
        connection.close()
        return answer, text

    @property
    def token(self):
        return re.search(r'name="vote-token" content="([^"]+)"', self.ask("GET")[1])[1]

    def vote(self, id_, vote, **changed):
        headers = {
            "Content_Type": "application/json",
            "Origin": f"http://{self.host}",
            "X_Vote_Token": changed.pop("token", None) or self.token,
        } | changed
        headers = {k: v for k, v in headers.items() if v is not None}
        body = json.dumps({"id": id_, "vote": vote})
        return self.ask("POST", "/vote", body, **headers)[0].status

    def saved(self):
        path = self.data / "votes.json"
        return (
            {k: v["vote"] for k, v in json.loads(path.read_text()).items()} if path.exists() else {}
        )
