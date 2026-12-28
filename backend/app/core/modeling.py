"""Statistical models: an averaged Poisson GLM and gradient-boosted trees, with an over-dispersed count distribution
around the mean and probabilities calibrated on games the model had not seen."""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize, nnls
from scipy.stats import nbinom, poisson
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import PoissonRegressor
from sklearn.preprocessing import StandardScaler


@dataclass(frozen=True)
class Feat:
    """neutral: value (or column name) meaning 'nothing unusual here'. Used to measure what each group contributes."""
    col: str
    group: str
    neutral: float | str = 0.0
    level: bool = False  # level features enter the GLM in logs


GROUPS = {
    "form": "Recent form",
    "role": "Playing time and role",
    "team": "Team-mate availability",
    "opp": "Opponent matchup",
    "env": "Game environment and rest",
}


class MeanModel:
    def __init__(self, feats: list[Feat], big: bool):
        self.feats, self.big = feats, big

    def _x(self, d):
        X = d[[f.col for f in self.feats]].astype(float)
        return X.fillna({f.col: d[f.neutral] if isinstance(f.neutral, str) else f.neutral for f in self.feats})

    def _g(self, X):
        Z = X.copy()
        for f in self.feats:
            if f.level:
                Z[f.col] = np.log(Z[f.col].clip(lower=0) + 0.1)
        return Z

    def fit(self, d, y):
        X, y = self._x(d), np.clip(np.asarray(y, float), 0, None)
        G = self._g(X)
        self.sc = StandardScaler().fit(G)
        self.glm = PoissonRegressor(alpha=0.01, max_iter=300).fit(self.sc.transform(G), y)
        self.gbm = HistGradientBoostingRegressor(
            loss="poisson", learning_rate=0.05, max_iter=140 if self.big else 80, max_leaf_nodes=12 if self.big else 6,
            min_samples_leaf=120 if self.big else 40, l2_regularization=5.0, random_state=7).fit(X, y)
        return self

    def predict(self, d):
        X = self._x(d)
        return 0.5 * self.glm.predict(self.sc.transform(self._g(X))) + 0.5 * self.gbm.predict(X)

    def drivers(self, d) -> pd.DataFrame:
        """Step from 'everything normal' to the full projection one group at a time. Steps add up exactly."""
        cur = d.copy()
        for f in self.feats:
            cur[f.col] = d[f.neutral] if isinstance(f.neutral, str) else f.neutral
        prev = self.predict(cur)
        out = {"start": prev}
        for g in GROUPS:
            fs = [f for f in self.feats if f.group == g]
            if not fs:
                continue
            for f in fs:
                cur[f.col] = d[f.col]
            now = self.predict(cur)
            out[g], prev = now - prev, now
        return pd.DataFrame(out, index=d.index)


@dataclass
class Dist:
    """Variance = phi * mean + alpha * mean^2, as a negative binomial (Poisson when there is no excess spread)."""
    phi: float = 1.0
    alpha: float = 0.0

    @classmethod
    def fit(cls, mu, y):
        mu, y = np.asarray(mu, float), np.asarray(y, float)
        w = 1 / (mu ** 2 + mu.mean() * 0.1 + 0.1)
        c, _ = nnls(np.c_[mu, mu ** 2] * w[:, None], (y - mu) ** 2 * w)
        return cls(float(c[0]), float(c[1]))

    def var(self, mu):
        return self.phi * mu + self.alpha * mu ** 2

    def over(self, mu, line):
        """P(stat > line)"""
        mu = np.maximum(np.asarray(mu, float), 0.01)
        v, k = self.var(mu), np.floor(line)
        nb = v > mu * 1.02
        vv = np.where(nb, v, mu * 1.5)
        return np.where(nb, nbinom.sf(k, mu ** 2 / (vv - mu), mu / vv), poisson.sf(k, mu))

    def quantile(self, mu, q):
        mu = np.maximum(np.asarray(mu, float), 0.01)
        v = self.var(mu)
        nb = v > mu * 1.02
        vv = np.where(nb, v, mu * 1.5)
        return np.where(nb, nbinom.ppf(q, mu ** 2 / (vv - mu), mu / vv), poisson.ppf(q, mu))

    def fair_line(self, mu):
        """The half-point line closest to a coin flip for this mean."""
        m = self.quantile(mu, 0.5)
        lo, hi = np.maximum(m - 0.5, 0.5), m + 0.5
        return np.where(np.abs(self.over(mu, lo) - 0.5) <= np.abs(self.over(mu, hi) - 0.5), lo, hi)


def logit(p):
    p = np.clip(p, 0.003, 0.997)
    return np.log(p / (1 - p))


@dataclass
class Calibrator:
    a: float = 0.0
    b: float = 1.0

    @classmethod
    def fit(cls, p, hit):
        x, y = logit(np.asarray(p, float)), np.asarray(hit, float)

        def loss(t):  # logistic loss with a light pull toward "leave the probability alone"
            z = t[0] + t[1] * x
            q = 1 / (1 + np.exp(-z))
            g = np.array([(q - y).sum(), ((q - y) * x).sum()]) + 10 * (t - np.array([0, 1]))
            return np.sum(np.logaddexp(0, z) - y * z) + 5 * np.sum((t - np.array([0, 1])) ** 2), g

        t = minimize(loss, np.array([0.0, 1.0]), jac=True, method="BFGS").x
        return cls(float(t[0]), float(max(t[1], 0.05)))

    def __call__(self, p):
        return 1 / (1 + np.exp(-(self.a + self.b * logit(p))))


# When a projection becomes a ranked prediction.
EDGE_MIN_P, EDGE_MIN_LEAN, FLOOR_MIN_P, FLOOR_MIN_SHARE = 0.58, 0.06, 0.80, 0.55
EDGE_MAX_NEUTRAL = 0.65  # "no goal tonight" is likely for almost anyone, so it says nothing and is never a call


def paused(track: dict | None) -> bool:
    """True when back-tested calls of this type came in clearly below their claimed chance, beyond bad luck."""
    if not track or not track.get("n"):
        return False
    gap = track["expected"] - track["hit_rate"]
    return gap > 0.05 and gap > 2 * np.sqrt(track["expected"] * (1 - track["expected"]) / track["n"])


def edge_call(p, p0, over_only=False):
    """p: chance of going over the line; p0: the same in this player's normal game. True where a call is justified."""
    over = np.asarray(p) >= 0.5
    side, normal = np.where(over, p, 1 - p), np.where(over, p0, 1 - p0)
    ok = (side >= EDGE_MIN_P) & (side - normal >= EDGE_MIN_LEAN) & (normal <= EDGE_MAX_NEUTRAL)
    return ok & over if over_only else ok


@dataclass
class Fitted:
    mean: MeanModel
    dist: Dist
    cal: Calibrator       # milestones such as "20+ points"
    cal_edge: Calibrator  # coin-flip lines, where picking the strongest signals needs more shrinkage
    metrics: dict
    resid_n: int = 0
    extra: dict = field(default_factory=dict)

    def p_over(self, mu, line):
        return self.cal(self.dist.over(mu, line))

    def p_edge(self, mu, line):
        return self.cal_edge(self.dist.over(mu, line))


def _floor_pick(p_of, mean, milestones):
    """Highest milestone cleared with at least FLOOR_MIN_P. Returns (line, prob) arrays with NaN where none fits."""
    line, prob = np.full(len(mean), np.nan), np.full(len(mean), np.nan)
    for m in sorted(milestones):
        p = p_of(m - 0.5)
        ok = (p >= FLOOR_MIN_P) & (m >= FLOOR_MIN_SHARE * mean)
        line, prob = np.where(ok, m - 0.5, line), np.where(ok, p, prob)
    return line, prob


def _bins(p, hit, edges):
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        k = (p >= lo) & (p < hi)
        if k.sum() >= 15:
            out.append({"lo": round(float(lo), 2), "hi": round(float(hi), 2), "n": int(k.sum()),
                        "predicted": round(float(p[k].mean()), 4), "actual": round(float(hit[k].mean()), 4)})
    return out


def split_blocks(d: pd.DataFrame):
    """train | calibrate | test by time. Whole seasons where there are enough of them, otherwise date quantiles."""
    seasons = sorted(d["season"].unique())
    if len(seasons) >= 3 and (d["season"] == seasons[-1]).sum() >= 150:
        b = np.where(d["season"] == seasons[-1], 2, np.where(d["season"] == seasons[-2], 1, 0))
    else:
        q1, q2 = d["ts"].quantile(0.5), d["ts"].quantile(0.75)
        b = np.where(d["ts"] > q2, 2, np.where(d["ts"] > q1, 1, 0))
    return b


def fit_market(d: pd.DataFrame, target: str, feats: list[Feat], milestones, recent_col: str, over_only=False) -> Fitted | None:
    """d: eligible historical rows with pre-game features. Evaluation is strictly out of sample."""
    b = split_blocks(d)
    if (b == 0).sum() < 250 or (b == 1).sum() < 100 or (b == 2).sum() < 60:
        return None
    y = d[target].to_numpy(float)
    big = len(d) > 8000
    oof = np.full(len(d), np.nan)
    oof[b == 1] = MeanModel(feats, big).fit(d[b == 0], y[b == 0]).predict(d[b == 1])
    oof[b == 2] = MeanModel(feats, big).fit(d[b <= 1], y[b <= 1]).predict(d[b == 2])
    base = d[f"{target}_base"].to_numpy(float)

    def edge_set(dist, k):
        fl = dist.fair_line(base[k])
        return dist.over(oof[k], fl), y[k] > fl

    def line_set(dist, k):
        a, b_ = edge_set(dist, k)
        ps, hs = [a], [b_]
        for m in milestones:
            near = (m > 0.45 * base[k]) & (m < 1.8 * base[k])
            ps.append(dist.over(oof[k], m - 0.5)[near])
            hs.append((y[k] > m - 0.5)[near])
        return np.concatenate(ps), np.concatenate(hs)

    # Honest test: spread and calibration learned on block 1 only, scored on block 2.
    k1, k2 = b == 1, b == 2
    dist = Dist.fit(oof[k1], y[k1])
    cal, ecal = Calibrator.fit(*line_set(dist, k1)), Calibrator.fit(*edge_set(dist, k1))
    yt, mt, bt = y[k2], oof[k2], base[k2]
    fl = dist.fair_line(bt)
    p, p0 = ecal(dist.over(mt, fl)), ecal(dist.over(bt, fl))
    hit = (yt > fl).astype(float)
    side_p, side_hit = np.where(p >= 0.5, p, 1 - p), np.where(p >= 0.5, hit, 1 - hit)
    call = edge_call(p, p0, over_only)
    fline, fp = _floor_pick(lambda L: cal(dist.over(mt, L)), mt, milestones)
    fk = ~np.isnan(fline)
    fhit = (yt > fline)[fk].astype(float)
    ap, ah = line_set(dist, k2)
    ap = cal(ap)
    rate = float(np.mean(ah))
    mae = lambda x: float(np.mean(np.abs(yt - x)))  # noqa: E731
    metrics = {
        "test_rows": int(k2.sum()), "test_from": str(d["game_date"][k2].min()), "test_to": str(d["game_date"][k2].max()),
        "train_rows": int((b <= 1).sum()),
        "mae": mae(mt), "mae_season_avg": mae(bt), "mae_recent": mae(d[recent_col].to_numpy(float)[k2]),
        "bias": float(np.mean(mt - yt)),
        "brier": float(np.mean((ap - ah) ** 2)), "brier_reference": rate * (1 - rate),
        "calibration": _bins(ap, ah.astype(float), np.linspace(0, 1, 11)),
        "calibration_error": float(sum(x["n"] * abs(x["predicted"] - x["actual"]) for x in _bins(ap, ah.astype(float), np.linspace(0, 1, 11))) / max(1, len(ap))),
        "edge": {"n": int(call.sum()), "hit_rate": float(side_hit[call].mean()) if call.any() else None,
                 "expected": float(side_p[call].mean()) if call.any() else None},
        "floor": {"n": int(fk.sum()), "hit_rate": float(fhit.mean()) if fk.any() else None,
                  "expected": float(fp[fk].mean()) if fk.any() else None},
    }
    metrics["skill_mae"] = 1 - metrics["mae"] / metrics["mae_season_avg"] if metrics["mae_season_avg"] else 0.0
    # Production: same recipe on everything known today.
    k = b >= 1
    dist = Dist.fit(oof[k], y[k])
    cal, ecal = Calibrator.fit(*line_set(dist, k)), Calibrator.fit(*edge_set(dist, k))
    return Fitted(MeanModel(feats, big).fit(d, y), dist, cal, ecal, metrics, int(k.sum()))
