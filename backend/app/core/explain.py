"""Turns a prediction's frozen evidence into a full written analysis. Every sentence is built from stored numbers, so the
explanation can never claim something the model did not see. Works for any sport because it reads only the spec."""
from .spec import SportSpec


def _n(v, d=1):
    return "—" if v is None else f"{v:.{d}f}"


def _pc(p):
    return f"{p * 100:.0f}%"


def _sg(v, d=1):
    v = round(v, d) or 0.0
    return "no change" if v == 0 else f"{v:+.{d}f}".replace("-", "−")


def _ch(v, d, unit):
    return "leaves the projection unchanged" if round(v, d) == 0 else f"changes the projection by {_sg(v, d)} {unit}"


def _ci(v, d, unit):
    return f"changing the projection by {_sg(v, d)} {unit}"


def _join(xs):
    xs = [x for x in xs if x]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def explain(spec: SportSpec, pr, player: dict, team: dict, opp: dict) -> dict:
    e, m = pr.evidence, spec.market(pr.market)
    st = spec.stat(pr.market)
    label, unit = (m.label if m else pr.market), (m.unit if m else "")
    d = 2 if st and st.decimals == 2 else 1
    a, x, o, name = e["averages"], e["exposure"], e["opponent"], player["name"]
    over, floor = pr.side == "over", pr.kind == "floor"
    need = f"{pr.line + 0.5:g} or more {unit}" if over else f"{pr.line - 0.5:g} or fewer {unit}"
    xpct = (spec.stat(x["stat"]) or st).percent
    xf = lambda v: "—" if v is None else f"{v * 100:.0f}%" if xpct else f"{v:.1f}"  # noqa: E731
    xl = x["label"].lower()
    sgn = 1 if over else -1
    S, against = [], []

    # 1 ---------------------------------------------------------------- why selected
    steps = [s for s in e["drivers"]["steps"] if s["delta"] is not None]
    big = max(steps, key=lambda s: s["delta"] * sgn, default=None)
    t = [f"The model projects {_n(e['projection'], d)} {unit} for {name} against {opp['name']}, and gives a {_pc(pr.probability)} chance of {need}."]
    if floor:
        t.append(f"This is a high-floor call. Of the quoted milestones, {pr.line + 0.5:g} is the highest one {name} is expected to reach at least four times in five. It says the outcome is likely; it does not say the performance will be unusual.")
    else:
        t.append(f"The line of {pr.line:g} is set at this player's own level, where a normal game would go {'over' if over else 'under'} about {_pc(pr.probability - e['lean'])} of the time. Tonight's circumstances move that by {e['lean'] * 100:.0f} percentage points, which is what earned the call.")
        if big and big["delta"] * sgn > 0:
            t.append(f"The largest push comes from {big['label'].lower()}, worth {_sg(big['delta'], d)} {unit}.")
    t.append(f"The middle half of simulated outcomes runs from {e['range']['p25']:g} to {e['range']['p75']:g}, so a wide spread of results is normal.")
    S.append(dict(id="why", title=f"Why {name} was selected", text=t))

    # 2 ---------------------------------------------------------------- trends
    t, hits = [], e["hits"]
    ws = [w for w in spec.windows if a.get(f"l{w}") is not None]
    if ws:
        t.append("Average by window: " + ", ".join(f"last {w}: {_n(a[f'l{w}'], d)}" for w in ws) + f". Season: {_n(a['season'], d)} over {e['games']['season']} games.")
    good = []
    for w in ws:
        h = hits.get(f"l{w}")
        if h:
            k = h[0] if over else h[1] - h[0]
            good.append((w, k, h[1]))
    if good:
        t.append(f"This outcome ({need}) happened in " + _join([f"{k} of the last {n}" for _, k, n in good]) + ".")
        sh = e.get("season_hits")
        if sh and sh[1]:
            k = sh[0] if over else sh[1] - sh[0]
            t.append(f"Across the season it happened in {k} of {sh[1]} games ({_pc(k / sh[1])}).")
    form = next((s["delta"] for s in steps if s["key"] == "form"), 0) or 0
    t.append(f"Recent form {_ch(form, d, unit)}. Recent games count for more, but they are pulled toward the longer record because short streaks rarely last.")
    S.append(dict(id="trends", title="Statistical trends behind it", text=t))

    # 3 ---------------------------------------------------------------- recent vs season
    t = []
    l5w = next((w for w in ws if w >= 5), None)
    if l5w and a["season"]:
        diff = a[f"l{l5w}"] - a["season"]
        rel = diff / a["season"]
        word = "in line with" if abs(rel) < 0.08 else "above" if rel > 0 else "below"
        t.append(f"Over the last {l5w} games {name} averages {_n(a[f'l{l5w}'], d)}, {word} the season average of {_n(a['season'], d)}" + (f" by {abs(rel) * 100:.0f}%." if word != "in line with" else "."))
        if abs(rel) >= 0.08 and (rel > 0) != over:
            against.append(f"Recent form points the other way: the last {l5w} games average {_n(a[f'l{l5w}'], d)} against {_n(a['season'], d)} for the season.")
    if a.get("previous_season") is not None:
        t.append(f"Last season's average was {_n(a['previous_season'], d)}. The model starts from a blend of both seasons, currently {_n(e['blend'], d)}.")
    sp = e["splits"]
    if sp["home"] is not None and sp["away"] is not None:
        t.append(f"Home: {_n(sp['home'], d)} in {sp['home_n']} games. Away: {_n(sp['away'], d)} in {sp['away_n']}. This game is {'at home' if e['is_home'] else 'away'}. The model uses a league-wide venue effect, because one player's split is mostly noise.")
    S.append(dict(id="recent", title="Recent performance against the season", text=t))

    # 4 ---------------------------------------------------------------- opponent
    t, f = [], o.get("factor") or 1.0
    if o.get("allowed") is not None:
        t.append(f"{opp['name']} allow {_n(o['allowed'], d)} {unit} per game to {o['group']}; the league average is {_n(o['league'], d)}. That ranks {o['rank']} of {o['of']}, where 1 allows the most.")
    if abs(f - 1) < 0.02:
        t.append("After adjusting for who they have faced, this defence is close to neutral for the category.")
    else:
        t.append(f"After adjusting for the quality of players they have faced, they give up {abs(f - 1) * 100:.0f}% {'more' if f > 1 else 'less'} than expected.")
        if (f > 1) != over:
            against.append(f"The matchup leans the wrong way: {opp['name']} allow {abs(f - 1) * 100:.0f}% {'more' if f > 1 else 'less'} than expected to {o['group']}.")
    od = next((s["delta"] for s in steps if s["key"] == "opp"), None)
    if od is not None:
        t.append(f"In total the opponent {_ch(od, d, unit)}.")
    vs = e["vs_opponent"]
    if vs["n"]:
        t.append(f"{name} has {vs['n']} earlier game{'s' if vs['n'] != 1 else ''} against them in the data, averaging {_n(vs['avg'], d)}. That is shown for context and is not used as a direct input, because the sample is small and rosters change.")
    else:
        t.append(f"There are no earlier games against {opp['name']} in the data.")
    S.append(dict(id="opponent", title="How the opponent affects the matchup", text=t, facts=e["extra"]))

    # 5 ---------------------------------------------------------------- injuries
    t, inj = [], e["injury"]
    if inj:
        t.append(f"{name} is listed as {inj['status']}" + (f" ({inj['injury']})" if inj["injury"] else "") + f" in the report for {inj['as_of']}. " + (inj["comment"] or ""))
        if inj["availability"] == "questionable":
            against.append(f"{name} is questionable. If the injury limits them, the projection is too high.")
    elif e["freshness"]["injuries_known"]:
        t.append(f"{name} is not on the latest injury report ({e['freshness']['injury_report'] or 'date not given'}).")
    else:
        t.append("No injury feed is connected for this league, so availability has not been checked.")
        against.append("Availability could not be checked because no injury feed is connected.")
    au = e.get("absence_unit") or "minutes"
    miss, back = [z for z in e["absences"] if z["delta"] > 0], [z for z in e["absences"] if z["delta"] < 0]
    fmt = lambda z: f"{z['name']} ({z['status']}" + (f", {z['injury']}" if z["injury"] else "") + f"; {abs(z['delta']) * (100 if au.startswith('snap') else 1):.1f} {au})"  # noqa: E731
    if miss:
        t.append(f"Missing team-mates free up opportunity. The figure in brackets is the {au} per game not already reflected in recent form: " + _join([fmt(z) for z in miss]) + ".")
    if back:
        t.append("Team-mates expected back, who take opportunity away: " + _join([fmt(z) for z in back]) + ".")
    td = next((s["delta"] for s in steps if s["key"] == "team"), None)
    if td is not None:
        t.append(f"Together, team-mate availability {_ch(td, d, unit)}." if miss or back else "No notable team-mate absences affect this projection.")
        if td * sgn > 0.12 * abs(e["projection"]):
            against.append(f"A large part of this projection depends on {'team-mates staying out' if over else 'team-mates returning'}. A late change to the injury report would weaken it.")
    if e["questionable"]:
        t.append(f"Still uncertain on the same team: {_join(e['questionable'])}. Those who played last time out are assumed to play; anyone coming back from an absence counts at half their usual share.")
        against.append(f"{_join(e['questionable'][:3])} {'is' if len(e['questionable']) == 1 else 'are'} questionable, so roles may change before the game.")
    S.append(dict(id="injuries", title="Injuries and availability", text=t))

    # 6 ---------------------------------------------------------------- playing time
    t = []
    ex, sea = x["expected"], x["season"]
    if ex is not None and sea:
        ch = ex / sea - 1
        t.append(f"Expected {xl}: {xf(ex)}, against {xf(sea)} for the season and {xf(x['l5'])} over the last five games.")
        t.append("Playing time is not expected to change much." if abs(ch) < 0.06 else f"That is {abs(ch) * 100:.0f}% {'more' if ch > 0 else 'less'} than usual, and it feeds straight into the projection.")
        if abs(ch) >= 0.06 and (ch > 0) != over:
            against.append(f"Expected {xl} moves against the call ({xf(ex)} compared with {xf(sea)}).")
    elif sea is not None:
        t.append(f"{x['label']} averages {xf(sea)} this season and {xf(x['l5'])} over the last five games.")
    t.append(f"Game-to-game variation in {xl} is {'low' if x['cv'] < 0.18 else 'moderate' if x['cv'] < 0.35 else 'high'} (about {x['cv'] * 100:.0f}% of the average over ten games).")
    if x["cv"] >= 0.35:
        against.append(f"The role is unstable: playing time ({xl}) varies by about {x['cv'] * 100:.0f}% from game to game.")
    if e["game"].get("win") is not None:
        t.append(f"The team model gives {team['name']} a {_pc(e['game']['win'])} chance to win, projecting {_n(e['game']['score'])} to {_n(e['game']['opp_score'])}.")
    S.append(dict(id="role", title="Expected playing time", text=t))

    # 7 ---------------------------------------------------------------- against
    for s in steps:
        if s["delta"] * sgn < -0.02 * abs(e["projection"]) and s["key"] not in ("opp",):
            against.append(f"{s['label']} works against the call, {_ci(s['delta'], d, unit)}.")
    for w, k, n in good:
        if k / n < 0.5:
            against.append(f"The outcome happened in only {k} of the last {n} games.")
            break
    for q in e["extra"]:
        if q["tone"] == ("down" if over else "up"):
            against.append(f"{q['label']}: {q['value']} ({q['detail']}).")
    if e["freshness"]["unreported_games"]:
        against.append(f"{e['freshness']['unreported_games']} recently played games are not in the data source yet, so the newest results are missing from these averages.")
    S.append(dict(id="against", title="What contradicts this prediction", text=[] if against else ["No tracked input points clearly the other way. That does not make the outcome certain."], bullets=list(dict.fromkeys(against))))

    # 8 ---------------------------------------------------------------- what could go wrong
    tr = e["track_record"]
    k = tr["floor" if floor else "edge"]
    risks = [f"At {_pc(pr.probability)}, this is expected to fail {_pc(1 - pr.probability)} of the time even if the model is exactly right."]
    if k["n"] >= 40:
        risks.append(f"In the back-test on games the model had not seen ({tr['test_from']} to {tr['test_to']}), {k['n']:,} calls like this in {label.lower()} came in {_pc(k['hit_rate'])} of the time, against {_pc(k['expected'])} predicted.")
    else:
        risks.append(f"The back-test holds only {k['n']} calls of this type in {label.lower()}, so its track record is thin.")
    risks.append(f"The typical miss in this category is {_n(tr['mae'], d)}, compared with {_n(tr['mae_season_avg'], d)} from using the season average alone.")
    risks += e["limitations"]
    S.append(dict(id="risks", title="What could make it wrong", text=[], bullets=risks))
    return {"headline": f"{name}: {need}", "need": need, "sections": S, "risk_summary": (list(dict.fromkeys(against)) or risks)[:3]}
