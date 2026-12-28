"""Freeze the running app into a folder of static files that any web host can serve.

Start the server with a high API_RATE_PER_MINUTE first, because this reads every page.

cd frontend && npx vite build --mode snapshot && cd .. && python scripts/snapshot.py --leagues nba nfl
"""
import argparse
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
a = argparse.ArgumentParser()
a.add_argument("--leagues", nargs="+", default=["nba", "nfl"])
a.add_argument("--url", default="http://localhost:8000")
a.add_argument("--out", default=str(ROOT / "dist-snapshot"))
a.add_argument("--private", action="store_true", help="include lines from feeds you hold a key for. Only for a copy that you alone can open")
a = a.parse_args()


def get(p):
    with urlopen(a.url + "/api" + p) as r:
        return json.load(r)


def many(paths):
    with ThreadPoolExecutor(6) as ex:
        return dict(zip(paths, ex.map(get, paths)))


q = lambda **k: "?" + urlencode({x: v for x, v in k.items() if v != ""})  # noqa: E731
L = get("/leagues")
L["leagues"] = [x for x in L["leagues"] if x["id"] in a.leagues]
for x in L["leagues"]:
    x["job"], x["problems"] = None, []
today = date.fromisoformat(L["today"])
day = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
G, preds, players, wanted = {"/leagues": L}, [], {}, set()
src = get("/sources")
G["/sources"] = {**src, "rows": [r for r in src["rows"] if r["league_id"] in a.leagues], "jobs": {}}
G |= many(["/history/summary"] + ["/odds/results/summary"] + ["/odds/results/summary" + q(league=x) for x in a.leagues])
odds = get("/odds/status")
# Prices are only true for minutes, so the page shows each with the time it was seen, never as current. Unless the copy is
# private it carries only Kalshi's openly published ones: the licences of the other feeds do not allow passing on their data.
pick = {} if a.private else {"books": "kalshi"}


def pages(p, **k):
    rows, off, n = [], 0, 200
    while True:
        r = get(p + q(limit=n, offset=off, **k, **pick))
        rows += r["rows"]
        off += n
        if off >= r["total"]:
            return rows


props = [x for x in pages("/odds/tracking", only="live") if x["league"] in a.leagues]
moves = [x for x in pages("/odds/moves") if x["league"] in a.leagues]
used = Counter(z["book"] for x in props for z in x["quotes"])
keyed = lambda p: p["connected"] and (a.private or p["keyless"])  # noqa: E731
G["/odds/status"] = {**odds, "connected": bool(props), "sportsbooks": odds["sportsbooks"] and a.private, "scheduler": False, "providers": [{**p, "connected": keyed(p) and bool(props), "status": p["status"] if keyed(p) else "missing", "last_success": p["last_success"] if keyed(p) else None, "next_due": None} for p in odds["providers"]],
                     "books": [{**b, "lines": used[b["id"]], "last_seen": b["last_seen"] if used[b["id"]] else None} for b in odds["books"] if b["known"]]}
# What each sportsbook's own price is worth, for the sportsbook filter.
by_book, words = {}, {}
for b in used:
    r = get("/odds/opportunities" + q(books=b, limit=200))
    by_book[b] = {x["id"]: x["value"] for x in r["rows"]}
    words |= {h["id"]: h["why"] for h in r["held"]}
words |= {h["id"]: h["why"] for h in get("/odds/opportunities?limit=1&min_score=100")["held"]}
for lid in a.leagues:
    G |= many([f"/{x}{q(league=lid)}" for x in ("dashboard", "teams", "injuries", "history/summary")] + [f"/models/{lid}"])
    gm = many(["/games" + q(league=lid, date_from=day(0), date_to=day(9)), "/games" + q(league=lid, date_from=day(-10), date_to=day(-1))])
    G |= gm
    games = [g["id"] for v in gm.values() for g in v]
    G |= many([f"/games/{g}" for g in games])
    G |= many([f"/teams/{t['id']}" for t in G[f"/teams{q(league=lid)}"]])
    own, off = [], 0
    for kind in ("edge", "floor"):
        off = 0
        while True:
            r = get("/predictions" + q(league=lid, kind=kind, limit=300, offset=off))
            own += r["rows"]
            off += 300
            if off >= r["total"]:
                break
        G[f"/predictions:{lid}"] = {k: r[k] for k in ("considered", "skipped")} | {"games": G.get(f"/predictions:{lid}", {}).get("games", []) + r["games"]}
    seen = {}
    for g in G[f"/predictions:{lid}"]["games"]:
        seen[g["id"]] = g
    G[f"/predictions:{lid}"]["games"] = list(seen.values())
    preds += own
    rows, first, off = [], get("/players" + q(league=lid, limit=200)), 0
    while off < first["total"]:
        rows += get("/players" + q(league=lid, limit=200, offset=off))["rows"]
        off += 200
    players[lid] = {"rows": [r for r in rows if r["games"]], "sort": first["sort"], "positions": first["positions"]}
    wanted |= {p["player"]["id"] for p in own} | {r["id"] for r in rows[:150]}
wanted |= {x["player"]["id"] for x in props if x["player"]["id"]}
every = [G[f"/predictions:{x}"] for x in a.leagues]
sk = {}
for e in every:
    for k, v in e["skipped"].items():
        sk[k] = sk.get(k, 0) + v
G["/predictions:"] = {"considered": sum(e["considered"] for e in every), "skipped": sk, "games": [g for e in every for g in e["games"]]}
G |= many([f"/predictions/{p['id']}" for p in preds])
pg = many([f"/players/{p}" for p in sorted(wanted)])
for v in pg.values():
    v["log"] = v["log"][:38]
G |= pg
G |= many([f"/odds/players/{p}" for p in sorted({x["player"]["id"] for x in props if x["player"]["id"]})])
G |= many([f"/odds/props/{x['id']}" for x in props])
s = {**G[f"/history/summary{q(league=a.leagues[0])}"]}
by_id = {x["id"]: x for x in props}
trim = lambda x: {k: v for k, v in x.items() if k == "id" or k not in by_id[x["id"]] or by_id[x["id"]][k] != v}  # noqa: E731
for p, v in G.items():  # what props.json already holds is not saved twice
    if p.startswith("/odds/players/"):
        v["rows"] = [trim(x) for x in v["rows"] if x["id"] in by_id]
    elif p.startswith("/odds/props/"):
        G[p] = trim(v)
c = [G[f"/history/summary{q(league=x)}"]["counts"] for x in a.leagues]
s["counts"] = {k: sum(x[k] for x in c) for k in c[0]}
G["/history/summary"] = s
PARTS = 90


def pack(v):
    """Lists of alike objects become one row of names and rows of values; frontend/src/snapshot.ts opens them again."""
    if isinstance(v, dict):
        return {k: pack(x) for k, x in v.items()}
    if isinstance(v, list):
        if len(v) > 2 and all(isinstance(x, dict) and x.keys() == v[0].keys() for x in v) and v[0]:
            ks = list(v[0])
            return {"~k": ks, "~r": [[pack(x[k]) for k in ks] for x in v]}
        return [pack(x) for x in v]
    return v


def part(p):
    h = 0
    for ch in p:
        h = (h * 31 + ord(ch)) % 1000003
    return h % PARTS


core, detail = {}, [{} for _ in range(PARTS)]
for p, v in G.items():
    if p.startswith("/predictions/") or p.startswith("/players/") or p.startswith("/teams/") or p.startswith("/games/") or p.startswith("/odds/players/") or p.startswith("/odds/props/"):
        detail[part(p)][p] = v
    else:
        core[p] = v
out = Path(a.out)
out.mkdir(exist_ok=True)
dump = lambda n, o: (out / n).write_text(json.dumps(pack(o), separators=(",", ":"), ensure_ascii=False))  # noqa: E731
size = dump("core.json", {"at": datetime.now(timezone.utc).isoformat(), "get": core, "predictions": preds, "players": players})
lines = dump("props.json", {"props": props, "moves": moves, "byBook": by_book, "held": words})
rest = sum(dump(f"d{n}.json", d) for n, d in enumerate(detail))
html = (ROOT / "frontend" / "dist-snapshot" / "index.html").read_text()
about = "Fieldhouse: a sports statistics dashboard with player projections and probability estimates for the NBA, NFL and NHL. This is a saved copy with frozen data. Browse games, rank predictions, open the reasoning behind each one, search players and see model accuracy. Dark, dense, like a stats site."
html = re.sub(r"(<title>.*?</title>)", lambda m: f'{m[1]}<meta name="claude:search" content="{about}"><meta name="fieldhouse-parts" content="{PARTS}">', html, count=1)
(out / "index.html").write_text(html)
print(f"{out}: core {size / 1e6:.1f} MB, lines {lines / 1e6:.1f} MB, details {rest / 1e6:.0f} MB, {len(props)} props at {len(used)} sportsbooks, {len(preds)} predictions, {len(pg)} player pages")
