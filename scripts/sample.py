"""Pick the listings for the M4 check: the top 10 and 10 random ones from other sources.

uv run python scripts/sample.py [seed]
uv run python scripts/sample.py [seed] Tacto "Man Group"    one from each of these sources
"""

import json
import random
import sys
from datetime import date
from pathlib import Path

from career_watch.config import load_config
from career_watch.fit import Match, judge
from career_watch.store import Store, revive

ROOT = Path(__file__).parent.parent


def main() -> None:
    cfg = load_config(ROOT / "config.yaml")
    store = Store.load(ROOT / "data" / "openings.json")
    judged = {i: judge(revive(r["opening"]), cfg, date.today()) for i, r in store.openings.items()}
    ranked = sorted(
        ((i, m) for i, m in judged.items() if isinstance(m, Match)), key=lambda x: -x[1].score
    )
    names = set(sys.argv[2:])
    if names:
        ranked = [(i, m) for i, m in ranked if m.opening.source in names]
    most = len(names) or 10
    top, rest = (ranked[:0], ranked) if names else (ranked[:10], ranked[10:])
    random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1).shuffle(rest)
    picked, sources = [], set()
    for i, m in rest:  # one per source, so that many sources are checked
        if m.opening.source not in sources and len(picked) < most:
            sources.add(m.opening.source)
            picked.append((i, m))
    for i, m in top + picked:
        o, d = m.opening, m.opening.deadline
        shown = {
            "id": i,
            "title": o.title,
            "also": o.also,
            "org": o.org,
            "kind": m.kind,
            "places": o.places,
            "remote": o.remote,
            "starts": o.starts,
            "ends": o.ends,
            "deadline": {"status": d.status, "day": d.day, "time": d.time},
            "deadline_quote": d.quote,
            "deadline_note": d.note,
            "points": m.points,
            "links": o.links,
        }
        print(json.dumps(shown, ensure_ascii=False, default=str, indent=1))


if __name__ == "__main__":
    main()
