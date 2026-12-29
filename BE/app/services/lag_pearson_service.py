"""Train-only Pearson, Spearman and mutual information for lag windows."""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd
from sklearn.feature_selection import mutual_info_regression

from app.services.eda_relationship_statistics import coefficient

CorrelationMethod = Literal["pearson", "spearman", "mi"]
MI_NEIGHBORS = (3, 5, 7)
MI_SETTINGS = {"discrete_features": False, "n_neighbors": MI_NEIGHBORS[0], "random_state": 42}


@dataclass
class PearsonPair:
    n: int = 0
    mean_x: float = 0.0
    mean_y: float = 0.0
    xx: float = 0.0
    yy: float = 0.0
    xy: float = 0.0

    def add(self, x: float, y: float) -> None:
        self.n += 1
        dx, dy = x - self.mean_x, y - self.mean_y
        self.mean_x += dx / self.n
        self.mean_y += dy / self.n
        self.xx += dx * (x - self.mean_x)
        self.yy += dy * (y - self.mean_y)
        self.xy += dx * (y - self.mean_y)

    def value(self) -> float | None:
        if self.n < 2 or min(self.xx, self.yy) <= 0 or not all(map(math.isfinite, (self.xx, self.yy, self.xy))):
            return None
        return coefficient(self.xx, self.yy, self.xy)


@dataclass
class StoredPair:
    xs: list[float] = field(default_factory=list)
    ys: list[float] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.xs)

    def add(self, x: float, y: float) -> None:
        self.xs.append(x)
        self.ys.append(y)

    def constant(self) -> bool:
        return min(self.xs) == max(self.xs) or min(self.ys) == max(self.ys)


class SpearmanPair(StoredPair):
    def value(self) -> float | None:
        if self.n < 2 or self.constant():
            return None
        x = pd.Series(self.xs).rank(method="average")
        y = pd.Series(self.ys).rank(method="average")
        value = float(x.corr(y))
        return max(-1.0, min(1.0, value)) if math.isfinite(value) else None


class MutualInformationPair(StoredPair):
    def value(self, n_neighbors: int, *, reverse: bool = False) -> float | None:
        if self.n <= n_neighbors:
            return None
        if self.constant():
            return 0.0
        settings = {**MI_SETTINGS, "n_neighbors": n_neighbors}
        x, y = (self.ys, self.xs) if reverse else (self.xs, self.ys)
        value = float(mutual_info_regression(np.asarray(x).reshape(-1, 1), y, **settings)[0])
        return value if math.isfinite(value) else None


def valid_lag_value(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def analyze_train_lags(samples: Iterable[dict], train_sessions: set[str], lag_count: int,
                       horizons: tuple[int, ...], method: CorrelationMethod = "pearson") -> dict:
    pair_type = {"pearson": PearsonPair, "spearman": SpearmanPair, "mi": MutualInformationPair}[method]
    pairs = [[pair_type() for _ in horizons] for _ in range(lag_count)]
    sample_count = 0
    for sample in samples:
        if sample["session_id"] not in train_sessions:
            continue
        used = False
        for index, x in enumerate(sample["lags"]):
            if not valid_lag_value(x):
                continue
            for target, y in enumerate(sample["targets"]):
                if valid_lag_value(y):
                    pairs[index][target].add(x, y)
                    used = True
        sample_count += int(used)
    result = {"sample_count": sample_count, "lags": list(range(1, lag_count + 1)), "horizons": list(horizons)}
    if method == "mi":
        estimates = []
        for neighbors in MI_NEIGHBORS:
            matrix = [[{"mi": pair.value(neighbors), "n": pair.n} for pair in row] for row in pairs]
            estimates.append({"n_neighbors": neighbors, "matrix": matrix, "rankings": _rankings(matrix, horizons, method)})
        return {**result, **estimates[0], "estimator": "mutual_info_regression", "unit": "nat",
                "configuration": MI_SETTINGS, "sensitivity": estimates}
    matrix = [[{method: pair.value(), "n": pair.n} for pair in row] for row in pairs]
    return {**result, "matrix": matrix, "rankings": _rankings(matrix, horizons, method)}


def _rankings(matrix: list[list[dict]], horizons: tuple[int, ...], method: CorrelationMethod) -> list[dict]:
    rankings = []
    for index, horizon in enumerate(horizons):
        entries = [{"lag": lag, **row[index]} for lag, row in enumerate(matrix, 1)]
        scores = entries if method == "mi" else [
            {**entry, "absolute": abs(entry[method])} for entry in entries if entry[method] is not None
        ]
        key = method if method == "mi" else "absolute"
        ranked = sorted((entry for entry in scores if entry[method] is not None),
                        key=lambda entry: (-entry[key], entry["lag"]))
        rankings.append({"horizon": horizon, "lags": [
            {**entry, "rank": rank} for rank, entry in enumerate(ranked, 1)
        ]})
    return rankings
