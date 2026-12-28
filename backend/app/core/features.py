"""Pre-game feature maths shared by all sports.

One rule holds everywhere: a row may only use games that finished before it. Every helper computes a value
"as of after this game", then shifts it by one game. Upcoming rows take the latest value, so training and live
projections run through identical code.
"""
import numpy as np
import pandas as pd


def _lag(hist, up, keys, post: pd.Series):
    """post is aligned to hist (sorted by date). Returns (pre-game values for hist, latest values for upcoming)."""
    g = post.groupby([hist[k] for k in keys], sort=False)
    last = g.last()
    idx = up[keys[0]] if len(keys) == 1 else pd.MultiIndex.from_frame(up[keys])
    return g.shift(1), pd.Series(last.reindex(idx).to_numpy(), index=up.index)


def _so_far(y, group, ts):
    """Mean of y within each group over all strictly earlier times."""
    d = pd.DataFrame({"g": group.to_numpy(), "t": ts.to_numpy(), "s": y.fillna(0).to_numpy(), "n": y.notna().to_numpy(float)})
    c = d.groupby(["g", "t"])[["s", "n"]].sum().groupby(level=0).cumsum().groupby(level=0).shift(1)
    return pd.Series((c["s"] / c["n"].where(c["n"] > 0)).reindex(pd.MultiIndex.from_arrays([d["g"], d["t"]])).to_numpy(), index=y.index)


def add_level(hist, up, col, name=None, k=5.0, spans=(5, 10, 20)):
    """Adds {name}_base (season mean shrunk toward the player's previous season) and {name}_e{span} recent-form means."""
    name = name or col
    y = hist[col].astype(float)
    pid, sea = hist["player_id"], hist["season"]
    # Previous-season mean. A player without one starts from what first-year players at the position averaged in earlier
    # seasons, or, in the oldest season loaded, from what the position had averaged up to that moment.
    sm = y.groupby([pid, sea]).mean().rename("m").reset_index().sort_values(["player_id", "season"])
    sm["prior"] = sm.groupby("player_id")["m"].shift(1)
    pos = hist.groupby("player_id")["pos"].last()
    sm["pos"] = sm["player_id"].map(pos)
    new = sm[sm["prior"].isna() & (sm["season"] > sm["season"].min())]
    for season in sorted(sm["season"].unique())[1:]:
        seen = new[new["season"] < season].groupby("pos")["m"].median()
        fill = sm["prior"].isna() & (sm["season"] == season)
        sm.loc[fill, "prior"] = sm.loc[fill, "pos"].map(seen)
    prior = pd.Series(sm.set_index(["player_id", "season"])["prior"].reindex(
        pd.MultiIndex.from_arrays([pid, sea])).to_numpy(), index=hist.index)
    prior = prior.fillna(_so_far(y, hist["pos"], hist["ts"]))
    n = y.notna().astype(float).groupby([pid, sea]).cumsum()  # games where the stat does not apply do not count
    k = np.where(prior.notna(), k, 0.0)
    post = (y.fillna(0).groupby([pid, sea]).cumsum() + k * prior.fillna(0)) / (n + k).replace(0, np.nan)
    hist[f"{name}_base"], up[f"{name}_base"] = _lag(hist, up, ["player_id"], post)
    gp = y.groupby(pid, sort=False)
    for s in spans:
        e = gp.ewm(span=s, min_periods=1, ignore_na=True).mean().reset_index(level=0, drop=True).reindex(hist.index)
        hist[f"{name}_e{s}"], up[f"{name}_e{s}"] = _lag(hist, up, ["player_id"], e)


def add_count(hist, up):
    """n_prior: career games in the data before this one; n_season: games this season."""
    a = hist.groupby("player_id").cumcount()
    hist["n_prior"] = a
    up["n_prior"] = up["player_id"].map(hist.groupby("player_id").size()).fillna(0)
    hist["n_season"] = hist.groupby(["player_id", "season"]).cumcount()
    cnt = hist.groupby(["player_id", "season"]).size()
    up["n_season"] = cnt.reindex(pd.MultiIndex.from_frame(up[["player_id", "season"]])).fillna(0).to_numpy()


def add_opponent(hist, up, col, span=15, shrink=6.0, clip=(0.6, 1.6)):
    """{col}_opp: how much more (>1) or less (<1) than expected this opponent has allowed to the position group.

    'Expected' is the sum of the opposing players' own averages, so a defence is not blamed for facing stars.
    """
    d = hist[["opp_id", "pos", "game_id", "ts", col, f"{col}_base"]].dropna()
    t = d.groupby(["opp_id", "pos", "game_id"], sort=False).agg(ts=("ts", "first"), a=(col, "sum"),
                                                                e=(f"{col}_base", "sum")).reset_index()
    t = t.sort_values("ts", kind="stable").reset_index(drop=True)
    m = t.groupby("pos")["e"].expanding().mean().reset_index(level=0, drop=True).reindex(t.index)
    g = t.groupby(["opp_id", "pos"], sort=False)
    w = g.cumcount() + 1
    n_eff = np.minimum(w, span)

    def ew(c):
        return g[c].ewm(span=span, min_periods=1).mean().reset_index(level=[0, 1], drop=True).reindex(t.index)

    post = ((ew("a") * n_eff + shrink * m) / (ew("e") * n_eff + shrink * m)).clip(*clip)
    pre, live = _lag(t, up, ["opp_id", "pos"], post)
    key = pd.MultiIndex.from_frame(hist[["opp_id", "pos", "game_id"]])
    hist[f"{col}_opp"] = pd.Series(pre.to_numpy(), index=pd.MultiIndex.from_frame(
        t[["opp_id", "pos", "game_id"]])).reindex(key).to_numpy()
    hist[f"{col}_opp"] = hist[f"{col}_opp"].fillna(1.0)
    up[f"{col}_opp"] = live.fillna(1.0)


def add_team_level(hist, up, team_hist, col, name, span=10, side="team_id"):
    """Recent team average of a team stat, attached to player rows through their team or their opponent."""
    t = team_hist.dropna(subset=[col]).sort_values("ts", kind="stable").reset_index(drop=True)
    post = t.groupby("team_id", sort=False)[col].ewm(span=span, min_periods=1).mean().reset_index(
        level=0, drop=True).reindex(t.index)
    q = pd.DataFrame({"team_id": up[side].to_numpy()}, index=up.index)
    pre, live = _lag(t, q, ["team_id"], post)
    lg = t[col].mean()
    pre = pre.fillna(t[col].expanding().mean().shift(1))  # a team's first game: the league so far
    s = pd.Series(pre.to_numpy(), index=pd.MultiIndex.from_frame(t[["team_id", "game_id"]]))
    s = s[~s.index.duplicated()]
    hist[name] = s.reindex(pd.MultiIndex.from_arrays([hist[side], hist["game_id"]])).fillna(lg).to_numpy()
    up[name] = live.fillna(lg)


def add_rest(hist, up, cap=7):
    pre = hist.groupby("player_id")["ts"].shift(1)
    hist["rest"] = ((hist["ts"] - pre).dt.total_seconds() / 86400).clip(0, cap).fillna(cap)
    # Days since the team's own last game counts for upcoming rows, including games still to be played before it.
    last = hist.groupby("team_id")["ts"].max()
    sched = up[["team_id", "ts"]].drop_duplicates().sort_values("ts")
    sched["prev"] = sched.groupby("team_id")["ts"].shift(1)
    sched["prev"] = sched["prev"].fillna(sched["team_id"].map(last))
    m = sched.set_index(["team_id", "ts"])["prev"]
    prev = pd.Series(m.reindex(pd.MultiIndex.from_frame(up[["team_id", "ts"]])).to_numpy(), index=up.index)
    up["rest"] = ((up["ts"] - prev).dt.total_seconds() / 86400).clip(0, cap).fillna(cap)


def expected_rotation(hist, up, weight: str, window=10, must=()):
    """Who is assumed to play in each upcoming game: {(game_id, team_id): set(player_ids)}.

    `up` already excludes anyone ruled out. Teams use a fairly fixed number of players, so take that many, ranked by usual
    role and recent appearances. Projecting everyone on the roster would hand out more playing time than a game contains.
    """
    out = {}
    if up.empty:
        return out
    season = up["season"].max()
    d = hist[hist["season"] == season].drop_duplicates(["game_id", "player_id"])
    for (gid, team), u in up.groupby(["game_id", "team_id"], sort=False):
        t = d[d["team_id"] == team]
        order = t.drop_duplicates("game_id").sort_values("ts")["game_id"].tail(window)
        if order.empty:
            out[(gid, team)] = set(u["player_id"])
            continue
        r = t[t["game_id"].isin(order)]
        size = int(np.ceil(r.groupby("game_id").size().mean()))
        last5 = r[r["game_id"].isin(order.tail(5))].groupby("player_id").size() / min(5, len(order))
        share = u["player_id"].map(last5).fillna(0.0)
        score = u[weight].fillna(0.0) * (0.5 + 0.5 * share) + 1e6 * u["player_id"].isin(must)
        out[(gid, team)] = set(u.loc[score.nlargest(size).index, "player_id"])
    return out


# How often a questionable player who missed the previous game plays. Measured on NFL injury reports for 2023-2025:
# 51% of 399 cases (69% of 643 when they had played the previous game). No comparable public NBA record was available.
RETURN_CHANCE = 0.5


def add_absences(hist, up, rotation: dict, weight: str, window=10, by=None, prefix="vac", doubt=()):
    """Opportunity freed by missing regulars, minus opportunity reclaimed by returning ones.

    p = share of the team's last `window` games a player appeared in. Someone out for a long time has p near 0,
    because recent team-mate form already reflects that absence. Past games use who actually played; upcoming games use
    the expected rotation in the same formula, so usual playing time plus freed time still adds up to one game's worth.
    `doubt` lists questionable players; one who missed the last game counts at RETURN_CHANCE instead of as a certain return.
    """
    groups = [None] + sorted(set(by.values())) if by else [None]
    cols = {g: f"{prefix}_{g}" if g else prefix for g in groups}
    rows, live, who = [], [], {}
    for (team, sea), d in hist.groupby(["team_id", "season"], sort=False):
        d = d.drop_duplicates(["game_id", "player_id"])
        order = d.drop_duplicates("game_id").sort_values("ts")["game_id"]
        W = d.assign(v=1.0).pivot(index="game_id", columns="player_id", values="v").reindex(order).fillna(0.0)
        B = d.pivot(index="game_id", columns="player_id", values=weight).reindex(order).ffill().bfill().fillna(0.0)
        P = W.rolling(window, min_periods=1).mean()
        Pp = P.shift(1).fillna(0.0)
        delta = (1 - W) * Pp * B - W * (1 - Pp) * (Pp > 0) * B
        pg = d.groupby("player_id")["pos"].last().reindex(W.columns)
        out = pd.DataFrame({cols[g]: (delta if g is None else delta.loc[:, (pg == g).to_numpy()]).sum(axis=1)
                            for g in groups})
        out["team_id"] = team
        rows.append(out.reset_index())
        for gid in up.loc[(up["team_id"] == team) & (up["season"] == sea), "game_id"].unique():
            here = W.columns.isin(list(rotation.get((gid, team), ()))).astype(float)
            here = np.where((here > 0) & W.columns.isin(list(doubt)) & (W.iloc[-1].to_numpy() == 0), RETURN_CHANCE, here)
            p1, b1 = P.iloc[-1], B.iloc[-1]
            dl = (1 - here) * p1 * b1 - here * (1 - p1) * (p1 > 0) * b1
            r = {"game_id": gid, "team_id": team}
            for g in groups:
                r[cols[g]] = float((dl if g is None else dl[(pg == g).to_numpy()]).sum())
            live.append(r)
            who[(gid, team)] = [(p, float(v)) for p, v in dl.items() if abs(v) >= 0.5]
    names = list(cols.values())
    key = ["team_id", "game_id"]
    H = pd.concat(rows).set_index(key)[names]
    H = H[~H.index.duplicated()]
    hist[names] = H.reindex(pd.MultiIndex.from_frame(hist[key])).fillna(0.0).to_numpy()
    if live:
        L = pd.DataFrame(live).set_index(key)[names]
        up[names] = L.reindex(pd.MultiIndex.from_frame(up[key])).fillna(0.0).to_numpy()
    else:
        up[names] = 0.0
    return who
