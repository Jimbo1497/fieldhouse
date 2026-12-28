"""The full written reasoning behind one prop. Built only from stored numbers, for and against."""
from ..core.explain import _join, _n, _pc, _sg
from ..core.module import mean_or_none
from .maths import decimal
from .value import HELD, MAX_GAP


def odds(p):
    return "—" if p is None else f"{p:+d}".replace("-", "−")


def history(x) -> list[dict]:
    """Every stored game for the player in this category, oldest first."""
    from .analysis import games_of
    return games_of([x["player"]["id"]]).pick(x["player"]["id"], x["market"])


def record(x, line, hist) -> dict:
    """Averages, and how often each window finished over, under or on the line."""
    out = {}
    if hist:
        cur = [g["value"] for g in hist if g["season"] == hist[-1]["season"]]
        for k, v in {"season": cur, **{f"l{n}": [g["value"] for g in hist[-n:]] if len(hist) >= n else [] for n in (5, 10, 20)}}.items():
            if v:
                out[k] = {"n": len(v), "avg": mean_or_none(v), "over": sum(z > line for z in v), "under": sum(z < line for z in v), "push": sum(z == line for z in v)}
    return out


def explain(x, b, hist) -> list[dict]:
    est, pay, line, over = x["estimate"], x["_payload"], b["line"], b["side"] == "over"
    name, unit, sg, side = x["player"]["name"], x["unit"], 1 if over else -1, b["side"]
    rec, v, S = record(x, line, hist), est["validation"], []
    against, opp = [], x["opponent"]["name"] if x["opponent"] else "the opponent"
    d = 2 if abs(est["projection"]) < 3 else 1
    sec = lambda i, t, text, bullets=(): S.append({"id": i, "title": t, "text": [z for z in text if z], "bullets": list(bullets)})  # noqa: E731
    good = f"{side} {line:g}"

    # why -----------------------------------------------------------------------
    t = [f"{b['book_name']} offers {name} {good} {unit} at {odds(b['price'])}. The app's projection is {_n(est['projection'], d)}, and its model gives the {side} a {_pc(b['p_model'])} chance" + (f", with a {_pc(b['p_push'])} chance of landing exactly on the line." if b["p_push"] > 0.005 else ".")]
    if b["one_sided"]:
        t.append(f"The price needs {_pc(b['p_implied'])} to break even. Only one side is priced, so that figure still contains the bookmaker's margin.")
    else:
        n = b["market_books"]
        t.append(f"With the bookmaker's margin removed, {'the sportsbook puts' if n == 1 else f'the middle of {n} sportsbooks at this line puts'} the chance at {_pc(b['p_market'])}. The gap is {b['gap'] * 100:+.1f} points.".replace("-", "−"))
    if b["qualifies"]:
        t.append(f"It is listed because the gap survives a stricter test: giving the market {_pc(1 - b['say'])} of the say, and removing the model's lean across the category, brings the chance to {_pc(b['cautious'])}, which still beats the {_pc(b['p_implied'])} this price needs.")
    else:
        t.append({"no_gap": "This does not qualify as an opportunity. The gap is too small once the margin and the market's own opinion are taken into account.",
                  "not_validated": f"This is not listed as an opportunity and no expected value is given. {v['why']}",
                  "unavailable": "This is not listed as an opportunity because of the injury report.",
                  "too_large": f"This is held back. A gap above {MAX_GAP * 100:.0f} points more often means the sportsbooks know something the data does not, such as late news, than that all of them are wrong.",
                  "exchange_only": "This is not listed as an opportunity. Only an exchange prices it, where a few traders can set the number, and no sportsbook confirms it.",
                  "leaning": f"This is not listed as an opportunity. Across this whole category the model currently sits {abs(x.get('_lean', 0)) * 100:.0f} points {'above' if x.get('_lean', 0) > 0 else 'below'} the market, so the gap is mostly that lean and not this player."}[b["held"]])
    t.append("The chance is a model's estimate. The averages further down are what actually happened.")
    sec("why", "Why it was selected" if b["qualifies"] else "How it compares", t)

    # season --------------------------------------------------------------------
    t, z = [], rec.get("season")
    if z:
        df = z["avg"] - line
        t.append(f"{name} averages {_n(z['avg'], d)} {unit} over {z['n']} games this season, {_n(abs(df), d)} {'above' if df > 0 else 'below'} the line." if abs(df) >= 0.05 else f"{name} averages {_n(z['avg'], d)} {unit} over {z['n']} games this season, level with the line.")
        k = z[side]
        t.append(f"The {side} would have won in {k} of those {z['n']} games ({_pc(k / z['n'])}).")
        if df * sg < 0:
            against.append(f"The season average of {_n(z['avg'], d)} is on the other side of the line.")
        if k * 2 < z["n"]:
            against.append(f"This side would have won only {k} of {z['n']} games this season.")
        t.append("An average on the right side of the line is not a reason by itself, because the sportsbook has the same average.")
    sec("season", "The line against the season average", t or ["No games are stored for this category this season."])

    # recent --------------------------------------------------------------------
    t, w = [], [(n, rec[f"l{n}"]) for n in (5, 10, 20) if f"l{n}" in rec]
    if w:
        t.append("Averages: " + ", ".join(f"last {n}: {_n(z['avg'], d)}" for n, z in w) + ".")
        t.append(f"The {side} at this line came in " + _join([f"{z[side]} of the last {n}" for n, z in w]) + ".")
        n, z = w[0]
        if sg * (z["avg"] - line) < 0:
            against.append(f"The last {n} games average {_n(z['avg'], d)}, on the other side of the line.")
    form = next((q["delta"] for q in pay["drivers"]["steps"] if q["key"] == "form"), 0) or 0
    t.append("Recent form leaves the projection unchanged." if round(form, d) == 0 else f"Recent form moves the projection by {_sg(form, d)}. Short streaks are pulled back toward the longer record.")
    sec("recent", "Recent performance against the line", t)

    # opponent ------------------------------------------------------------------
    o, t = est["opponent"], []
    f = o.get("factor") or 1
    if o.get("allowed") is not None:
        t.append(f"{opp} allow {_n(o['allowed'], d)} {unit} per game to {o['group']}, against a league average of {_n(o['league'], d)}. That ranks {o['rank']} of {o['of']}, where 1 allows the most.")
    t.append("Adjusted for who they have faced, they are close to neutral here." if abs(f - 1) < 0.02 else f"Adjusted for who they have faced, they allow {abs(f - 1) * 100:.0f}% {'more' if f > 1 else 'less'} than expected, which {'helps' if sg * (f - 1) > 0 else 'works against'} the {side}.")
    if sg * (f - 1) < -0.02:
        against.append(f"The matchup leans the other way: {opp} allow {abs(f - 1) * 100:.0f}% {'more' if f > 1 else 'less'} than expected.")
    vs = [g["value"] for g in hist if x["opponent"] and g["opp_id"] == x["opponent"]["id"]]
    if vs:
        t.append(f"In {len(vs)} stored game{'s' if len(vs) > 1 else ''} against them {name} averaged {_n(mean_or_none(vs), d)}. That is context only: the sample is small.")
    sec("opponent", "The opponent", t, [f"{q['label']}: {q['value']} ({q['detail']})" for q in pay.get("extra") or []])
    against += [f"{q['label']}: {q['value']} ({q['detail']})." for q in pay.get("extra") or [] if q["tone"] == ("down" if over else "up")]

    # injuries ------------------------------------------------------------------
    t, i, fr = [], x["injury"], pay.get("freshness") or {}
    t.append(f"{name} is listed {i['status']}" + (f" ({i['injury']})" if i["injury"] else "") + f" in the report for {i['as_of']}." if i else f"{name} is not on the latest injury report." if fr.get("injuries_known") else "No injury feed is connected for this league, so availability has not been checked.")
    if i and i["availability"] == "questionable":
        against.append(f"{name} is questionable.")
    au = pay.get("absence_unit") or "minutes"
    m_ = 100 if au.startswith("snap") else 1
    for sign, head in ((1, "Missing team-mates free up opportunity"), (-1, "Team-mates expected back take opportunity away")):
        who = [z for z in pay.get("absences") or [] if z["delta"] * sign > 0]
        if who:
            t.append(f"{head}: " + _join([f"{z['name']} ({z['status']}, {abs(z['delta']) * m_:.1f} {au})" for z in who]) + ".")
    td = next((q["delta"] for q in pay["drivers"]["steps"] if q["key"] == "team"), None)
    if td is not None:
        t.append("Together this leaves the projection unchanged." if round(td, d) == 0 else f"Together this moves the projection by {_sg(td, d)}.")
        if sg * td > 0.12 * abs(est["projection"]):
            against.append("Much of the projection depends on which team-mates play.")
    if pay.get("questionable"):
        t.append(f"Still uncertain on the same team: {_join(pay['questionable'])}.")
        against.append(f"{_join(pay['questionable'][:3])} may or may not play, which would change roles.")
    sec("injuries", "Injuries and the player's role", t)

    # playing time --------------------------------------------------------------
    e, t = est["exposure"], []
    pct = e["stat"].endswith(("pct", "share"))
    xf = lambda q: _pc(q) if pct and q is not None else _n(q, 1)  # noqa: E731
    if e.get("expected") is not None and e.get("season"):
        ch = e["expected"] / e["season"] - 1
        t.append(f"Expected {e['label'].lower()}: {xf(e['expected'])}, against {xf(e['season'])} for the season and {xf(e['l5'])} over the last five games.")
        t.append("No real change is expected." if abs(ch) < 0.06 else f"That is {abs(ch) * 100:.0f}% {'more' if ch > 0 else 'less'} than usual and is already in the projection.")
        if abs(ch) >= 0.06 and ch * sg < 0:
            against.append(f"The expected change in {e['label'].lower()} works against this side.")
    elif e.get("season") is not None:
        t.append(f"{e['label']} averages {xf(e['season'])} this season and {xf(e['l5'])} over the last five games.")
    t.append(f"It varies by about {est['cv'] * 100:.0f}% from game to game.")
    if est["cv"] >= 0.35:
        against.append(f"Playing time is unstable, varying by about {est['cv'] * 100:.0f}% from game to game.")
    sec("role", "Expected playing time", t)

    # other books ---------------------------------------------------------------
    live = [q for q in x["quotes"] if q["state"] == "live"]
    others, t, c = [q for q in live if q["book"] != b["book"]], [], x["compare"]
    if others:
        t.append(f"{len(live)} sportsbooks have a confirmed line. They run from {c['low']:g} to {c['high']:g}; the most common is {c['common']:g}." if c["low"] != c["high"] else f"All {len(live)} sportsbooks with a confirmed line show {c['common']:g}.")
        same = [q[side] for q in others if q["line"] == line and q[side]]
        if same:
            best = max(same, key=decimal)
            t.append(f"At the same line the best price elsewhere is {odds(best)}, against {odds(b['price'])} here.")
        t.append("Others: " + "; ".join(f"{q['book_name']} {q['line']:g} (over {odds(q['over'])}, under {odds(q['under'])})" for q in others) + ".")
    else:
        t.append("No other sportsbook has a confirmed line, so there is nothing to compare it with and no best price is claimed.")
        against.append("Only one sportsbook has a confirmed line, so the price has no second opinion.")
    sec("books", "The line against other sportsbooks", t)

    # odds ----------------------------------------------------------------------
    t = [f"{odds(b['price'])} is {b['decimal']:.2f} in decimal odds and breaks even at {_pc(b['p_implied'])}."]
    q = next((q for q in x["quotes"] if q["key"] == b["key"]), None)
    if q and q["margin"] is not None:
        t.append(f"Across both sides {b['book_name']} keeps a margin of {q['margin'] * 100:.1f}%.")
    if b["ev"] is not None:
        t.append(f"If the model's {_pc(b['p_model'])} were exactly right, the average return would be {b['ev'] * 100:+.1f}% of the stake. With the market given {_pc(1 - b['say'])} of the say it is {b['ev_cautious'] * 100:+.1f}%.".replace("-", "−"))
        t.append(f"An expected value is shown because the category passed its back-test: {v['tests']:,} unseen games, with percentages off by {v['calibration_error'] * 100:.1f} points on average. "
                 + (f"Against real sportsbook lines the model's side has won {_pc(v['live']['hit_rate'])} of {v['live']['n']} so far, against {_pc(v['live']['expected'])} claimed." if v.get("live") else "That test did not use sportsbook lines. The record against those starts from zero and is kept under Historical performance."))
    else:
        t.append(f"No expected value is given. {v['why']}")
    sec("price", "Whether the odds are favourable", t)

    # against and failure --------------------------------------------------------
    if sg * (est["projection"] - line) < 0:
        against.insert(0, f"The average projection of {_n(est['projection'], d)} is on the other side of the line. The case rests on the price and the shape of the outcomes.")
    if fr.get("unreported_games"):
        against.append(f"{fr['unreported_games']} recent games are not in the statistics yet.")
    against = list(dict.fromkeys(against))
    sec("against", "What contradicts it", [] if against else ["No tracked figure points clearly the other way. That does not make the outcome likely."], against)
    fail = [f"Even if the estimate is exactly right, this side loses {_pc(1 - b['p_model_no_push'])} of the time.",
            f"The projection misses by {_n(v.get('mae'), d)} {unit} on average." if v.get("mae") is not None else None,
            f"Half of simulated games fall between {est['range']['p25']:g} and {est['range']['p75']:g}.",
            f"The price was confirmed at {b['seen_at'][11:16]} UTC and may already be gone.", x["market_note"] or None, *(pay.get("limitations") or [])]
    sec("fail", "What could make it fail", [], [z for z in fail if z])
    if b["held"]:
        S[0]["held"] = HELD[b["held"]]
    return S
