"""Opponent-adjusted team ratings for any sport: stat = level + offence(team) - defence(opponent) + home edge.
Recent games weigh more. Used for team projections and win probability."""
import numpy as np
import pandas as pd
from scipy.stats import norm


class Ratings:
    def __init__(self, half_life_days: float, ridge: float):
        self.hl, self.ridge = half_life_days, ridge

    def fit(self, t: pd.DataFrame, col: str, asof=None):
        """t: one row per team-game with team_id, opp_id, is_home, ts and the stat."""
        t = t.dropna(subset=[col])
        asof = asof or t["ts"].max()
        t = t[(t["ts"] <= asof) & (t["ts"] > asof - pd.Timedelta(days=self.hl * 6))]
        self.teams = {x: i for i, x in enumerate(sorted(set(t["team_id"]) | set(t["opp_id"])))}
        n, m = len(self.teams), len(t)
        w = 0.5 ** ((asof - t["ts"]).dt.total_seconds().to_numpy() / 86400 / self.hl)
        X = np.zeros((m, 2 * n + 1))
        r = np.arange(m)
        X[r, t["team_id"].map(self.teams)] = 1
        X[r, n + t["opp_id"].map(self.teams).to_numpy()] = -1
        X[:, -1] = np.where(t["is_home"], 0.5, -0.5)
        y = t[col].to_numpy(float)
        self.level = float(np.average(y, weights=w))
        A = (X * w[:, None]).T @ X + np.diag([self.ridge] * (2 * n) + [0.5])
        b = np.linalg.solve(A, (X * w[:, None]).T @ (y - self.level))
        self.off, self.deff, self.home, self.n = b[:n], b[n:2 * n], float(b[-1]), n
        return self

    def predict(self, team, opp, is_home, neutral=False):
        o = self.off[self.teams[team]] if team in self.teams else 0.0
        d = self.deff[self.teams[opp]] if opp in self.teams else 0.0
        return self.level + o - d + (0 if neutral else (0.5 if is_home else -0.5) * self.home)


def backtest_margin(t: pd.DataFrame, col: str, hl: float, ridge: float, min_date) -> dict:
    """Refit weekly through the test period and score each week's games using only earlier results."""
    d = t[(t["ts"] >= min_date) & t["is_home"]].dropna(subset=[col]).sort_values("ts")
    opp = t.set_index(["game_id", "team_id"])[col]
    pm, am = [], []
    for _, wk in d.groupby(pd.Grouper(key="ts", freq="7D")):
        if wk.empty:
            continue
        past = t[t["ts"] < wk["ts"].min()]
        if len(past) < 60:
            continue
        r = Ratings(hl, ridge).fit(past, col)
        for g in wk.itertuples():
            o = opp.get((g.game_id, g.opp_id))
            if o is None or pd.isna(o):
                continue
            pm.append(r.predict(g.team_id, g.opp_id, True) - r.predict(g.opp_id, g.team_id, False))
            am.append(getattr(g, col) - o)
    pm, am = np.array(pm), np.array(am)
    if len(pm) < 30:
        return {"n": len(pm), "sd": float(np.std(d[col]) * 1.3) if len(d) else 1.0}
    sd = float(np.sqrt(np.mean((pm - am) ** 2)))
    p, won = norm.cdf(pm / sd), am > 0
    return {"n": int(len(pm)), "sd": sd, "margin_mae": float(np.mean(np.abs(pm - am))),
            "margin_mae_home_only": float(np.mean(np.abs(am - am.mean()))),
            "winner_accuracy": float(np.mean((p > 0.5) == won)), "home_win_rate": float(won.mean()),
            "brier": float(np.mean((p - won) ** 2))}
