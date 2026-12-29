"""Train-only lag-to-lag dependence and descriptive Top-K grouping."""

from collections.abc import Iterable
from itertools import combinations, combinations_with_replacement
from statistics import mean

from app.services.lag_pearson_service import (
    MI_NEIGHBORS, MI_SETTINGS, MutualInformationPair, PearsonPair, SpearmanPair, valid_lag_value,
)


def _symmetric_mi(pair: MutualInformationPair, neighbors: int) -> float | None:
    forward = pair.value(neighbors)
    reverse = pair.value(neighbors, reverse=True) if forward is not None else None
    return (forward + reverse) / 2 if forward is not None and reverse is not None else None


def _pair_ranks(pairs: list[dict], method: str) -> dict[tuple[int, int], int]:
    valid = [pair for pair in pairs if pair[method] is not None]
    valid.sort(key=lambda pair: (-(pair[method] if method == "mi" else abs(pair[method])), pair["left"], pair["right"]))
    return {(pair["left"], pair["right"]): rank for rank, pair in enumerate(valid, 1)}


def top_k_redundancy(matrix: list[list[dict]], relevance_rankings: list[dict]) -> list[dict]:
    groups = []
    for ranking in relevance_rankings:
        ordered = [item["lag"] for item in ranking["lags"]]
        for k in range(2, len(matrix) + 1):
            lags = ordered[:k]
            pairs = [matrix[left - 1][right - 1] for left, right in combinations(lags, 2)] if len(lags) == k else []
            averages, counts = {}, {}
            for method in ("pearson", "spearman", "mi"):
                values = [abs(pair[method]) for pair in pairs if pair[method] is not None]
                averages[method] = mean(values) if values else None
                counts[method] = len(values)
            groups.append({"horizon": ranking["horizon"], "k": k, "lags": lags, "pair_count": len(pairs),
                           "averages": averages, "defined_pairs": counts})
    return groups


def analyze_train_redundancy(samples: Iterable[dict], train_sessions: set[str], lag_count: int,
                             relevance_rankings: list[dict]) -> dict:
    indices = list(combinations_with_replacement(range(lag_count), 2))
    pairs = {index: MutualInformationPair() for index in indices}
    sample_count = 0
    for sample in samples:
        if sample["session_id"] not in train_sessions:
            continue
        lags = sample["lags"]
        valid = [valid_lag_value(value) for value in lags]
        sample_count += int(any(valid))
        for left, right in indices:
            if valid[left] and valid[right]:
                pairs[left, right].add(lags[left], lags[right])

    matrix: list[list[dict]] = [[{} for _ in range(lag_count)] for _ in range(lag_count)]
    ranked_pairs = []
    sensitivity: dict[int, list[dict]] = {neighbors: [] for neighbors in MI_NEIGHBORS}
    for (left, right), pair in pairs.items():
        pearson = PearsonPair()
        for x, y in zip(pair.xs, pair.ys, strict=True):
            pearson.add(x, y)
        p = pearson.value()
        s = SpearmanPair(pair.xs, pair.ys).value()
        estimates = {} if left == right else {k: _symmetric_mi(pair, k) for k in MI_NEIGHBORS}
        cell = {"pearson": 1.0 if left == right and p is not None else p,
                "spearman": 1.0 if left == right and s is not None else s,
                "mi": estimates.get(MI_SETTINGS["n_neighbors"]), "n": pair.n}
        matrix[left][right] = matrix[right][left] = cell
        if left != right:
            identity = {"left": left + 1, "right": right + 1}
            ranked_pairs.append({**identity, **cell})
            for k, value in estimates.items():
                sensitivity[k].append({**identity, "mi": value, "n": pair.n})

    ranks = {method: _pair_ranks(ranked_pairs, method) for method in ("pearson", "spearman", "mi")}
    for pair in ranked_pairs:
        pair["ranks"] = {method: order.get((pair["left"], pair["right"])) for method, order in ranks.items()}
    for group in sensitivity.values():
        order = _pair_ranks(group, "mi")
        for pair in group:
            pair["rank"] = order.get((pair["left"], pair["right"]))
    return {"sample_count": sample_count, "lags": list(range(1, lag_count + 1)), "matrix": matrix,
            "pairs": ranked_pairs, "sensitivity": [{"n_neighbors": k, "pairs": group} for k, group in sensitivity.items()],
            "top_k": top_k_redundancy(matrix, relevance_rankings)}
