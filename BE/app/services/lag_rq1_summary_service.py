"""Descriptive RQ1 summaries from compatible, persisted Train analyses."""

import csv
import io
from itertools import combinations
from statistics import mean, pstdev
from typing import Iterator

from app.services.lag_pearson_service import SpearmanPair

METHODS = ("pearson", "spearman", "mi")
LABELS = {"pearson": "Pearson", "spearman": "Spearman", "mi": "MI"}


def compare_ranks(first: list, second: list, k: int) -> dict:
    """Lists are in saved rank order; undefined scores are absent."""
    a, b = ({item: rank for rank, item in enumerate(order, 1)} for order in (first, second))
    common = a.keys() & b.keys()
    pair = SpearmanPair()
    for item in sorted(common):
        pair.add(a[item], b[item])
    exact = sum(a[item] == b[item] for item in common)
    jaccard = None
    if len(first) >= k and len(second) >= k:
        top_a, top_b = set(first[:k]), set(second[:k])
        jaccard = len(top_a & top_b) / len(top_a | top_b)
    return {"same_leader": first[0] == second[0] if first and second else None, "common": len(common),
            "same_rank": exact, "match_rate": exact / len(common) if common else None,
            "spearman": pair.value(), "jaccard": jaccard}


def _rank_lists(rankings: list[dict]) -> dict[int, list[int]]:
    return {row["horizon"]: [item["lag"] for item in row["lags"]] for row in rankings}


def _sensitivity(configs: dict[int, dict], base: int, k: int) -> dict:
    def order(scores: dict) -> list:
        return sorted((item for item, value in scores.items() if value is not None), key=lambda item: (-scores[item], item))

    orders = {neighbors: order(scores) for neighbors, scores in configs.items()}
    ranks = {neighbors: {item: rank for rank, item in enumerate(items, 1)} for neighbors, items in orders.items()}
    baseline = orders[base]
    rows = []
    for item in sorted(set().union(*(scores.keys() for scores in configs.values()))):
        values = [scores.get(item) for scores in configs.values() if scores.get(item) is not None]
        estimates = []
        for neighbors, scores in configs.items():
            rank = ranks[neighbors].get(item)
            base_rank = ranks[base].get(item)
            estimates.append({"k": neighbors, "value": scores.get(item), "rank": rank,
                              "change": base_rank - rank if base_rank is not None and rank is not None else None})
        rows.append({"item": list(item) if isinstance(item, tuple) else item, "mean": mean(values) if values else None,
                     "std": pstdev(values) if len(values) >= 2 else None, "estimates": estimates})
    leaders = {neighbors: next(iter(items), None) for neighbors, items in orders.items()}
    return {"configs": [{"k": neighbors, "leader": list(leaders[neighbors]) if isinstance(leaders[neighbors], tuple) else leaders[neighbors],
                         **compare_ranks(baseline, items, k)} for neighbors, items in orders.items()], "rows": rows}


def _findings(result: dict) -> list[str]:
    leaders = [row["leaders"]["mi"] for row in result["leaders"]]
    known = [entry["lag"] for entry in leaders if entry is not None]
    if len(known) != len(leaders) or not known:
        relevance = "Chưa đủ kết quả MI để đối chiếu Lag đứng đầu ở tất cả Horizon."
    elif len(set(known)) == 1:
        relevance = f"Kết quả cho thấy Lag {known[0]} đứng đầu MI ở tất cả Horizon đang xét."
    else:
        relevance = "Kết quả sơ bộ cho thấy Lag đứng đầu MI thay đổi theo Horizon: " + ", ".join(
            f"+{row['horizon']} phút: Lag {row['leaders']['mi']['lag']}" for row in result["leaders"]) + "."
    comparable = [row for row in result["leaders"] if row["agreement"] is not None]
    agreements = sum(row["agreement"] == 3 for row in comparable)
    agreement = (f"Cả ba phương pháp chọn cùng Lag đứng đầu ở {agreements}/{len(comparable)} Horizon có đủ kết quả."
                 if comparable else "Chưa đủ kết quả để so đồng thuận giữa ba phương pháp.")
    changes = []
    for method, ranking in result["rankings"].items():
        for row in ranking["rows"]:
            ranks = [rank for rank in row["ranks"] if rank is not None]
            if len(ranks) >= 2:
                changes.append((max(ranks) - min(ranks), method, row["lag"]))
    largest = max(changes, default=None)
    movement = (f"Biên độ đổi hạng lớn nhất quan sát được là {largest[0]} bậc, ở Lag {largest[2]} theo {LABELS[largest[1]]}."
                if largest and largest[0] else "Không thấy thay đổi hạng trong các trường hợp so sánh được."
                if largest else "Chưa đủ hạng hợp lệ để mô tả mức thay đổi.")
    strongest = result["redundancy"]["strongest"]["mi"]
    redundancy = (f"Lag {strongest[0]['left']} và Lag {strongest[0]['right']} là cặp có MI Redundancy cao nhất trong lần chia này."
                  if strongest else "Chưa ước lượng được MI Redundancy cho cặp Lag khác nhau.")
    groups = [group for group in result["top_k"] if group["mi_relevance"] is not None and group["averages"]["mi"] is not None]
    if groups:
        selected = max(groups, key=lambda group: group["mi_relevance"])
        group_note = (f"Trong các nhóm so sánh được, nhóm +{selected['horizon']} phút có MI Relevance trung bình cao nhất "
                      f"({selected['mi_relevance']:.3f} nat) và MI Redundancy trung bình {selected['averages']['mi']:.3f} nat. "
                      "Mức liên quan cao không loại trừ khả năng dư thừa.")
    else:
        group_note = "Chưa có nhóm Top-K đủ số cặp để đối chiếu đồng thời relevance và redundancy."
    checked = [row for section in result["sensitivity"]["relevance"] + [result["sensitivity"]["redundancy"]]
               for row in section["configs"] if row["k"] != result["configuration"]["n_neighbors"] and row["same_leader"] is not None]
    changed = sum(row["same_leader"] is False for row in checked)
    stability = (f"Kết quả độ nhạy ghi nhận {changed}/{len(checked)} đối chiếu có đổi đối tượng đứng đầu so với cấu hình mặc định."
                 if checked else "Chưa đủ kết quả hợp lệ để đánh giá độ nhạy khi đổi số láng giềng.")
    return [relevance, agreement, movement, redundancy, group_note, stability]


def summarize_rq1(analyses: dict[str, dict], split: dict, lag_version: str, k: int) -> dict:
    p, s, mi, redundancy = (analyses[name] for name in (*METHODS, "redundancy"))
    keys = ("split_id", "dataset_id", "train_dates", "session_count", "sample_count", "lags", "horizons")
    if (any(item.get(key) != p.get(key) or key not in item for item in (p, s, mi, redundancy) for key in keys)
            or redundancy.get("lag_version") != lag_version or not mi.get("configuration")
            or mi.get("configuration") != redundancy.get("configuration")):
        raise ValueError("incompatible_analysis")
    horizons, lags = p["horizons"], p["lags"]
    tables = {method: {row["horizon"]: row["lags"] for row in analyses[method]["rankings"]} for method in METHODS}
    orders = {method: _rank_lists(analyses[method]["rankings"]) for method in METHODS}
    leaders, agreement, ranking_tables = [], [], {}
    for horizon in horizons:
        best = {method: next(iter(tables[method].get(horizon, [])), None) for method in METHODS}
        winner_ids = [item["lag"] for item in best.values() if item is not None]
        leaders.append({"horizon": horizon, "leaders": best,
                        "agreement": max(winner_ids.count(lag) for lag in winner_ids) if len(winner_ids) == len(METHODS) else None})
        for a, b in combinations(METHODS, 2):
            agreement.append({"horizon": horizon, "first": a, "second": b,
                              **compare_ranks(orders[a].get(horizon, []), orders[b].get(horizon, []), k)})
    for method in METHODS:
        by_horizon = {h: {lag: rank for rank, lag in enumerate(orders[method].get(h, []), 1)} for h in horizons}
        ranking_tables[method] = {
            "rows": [{"lag": lag, "ranks": [by_horizon[h].get(lag) for h in horizons]} for lag in lags],
            "similarity": [{"first": a, "second": b,
                            **compare_ranks(orders[method].get(a, []), orders[method].get(b, []), k)}
                           for a, b in combinations(horizons, 2)],
        }
    pairs = [pair for pair in redundancy["pairs"] if pair["left"] < pair["right"]]
    defined_mi = [pair["mi"] for pair in pairs if pair["mi"] is not None]
    strongest = {method: sorted((pair for pair in pairs if pair["ranks"][method] is not None),
                                key=lambda pair: pair["ranks"][method])[:3] for method in METHODS}
    if k == 1:
        groups = [{"horizon": h, "k": k, "lags": orders["mi"].get(h, [])[:1], "pair_count": 0,
                   "defined_pairs": dict.fromkeys(METHODS, 0), "averages": dict.fromkeys(METHODS)} for h in horizons]
    else:
        groups = [row for row in redundancy["top_k"] if row["k"] == k]
    groups = [{**group, "mi_relevance": mean(item["mi"] for item in tables["mi"][group["horizon"]][:k])
               if len(group["lags"]) == k else None} for group in groups]
    base = mi["configuration"]["n_neighbors"]
    relevance_sensitivity = []
    for column, horizon in enumerate(horizons):
        configs = {item["n_neighbors"]: {lag: item["matrix"][row][column]["mi"] for row, lag in enumerate(lags)}
                   for item in mi["sensitivity"]}
        relevance_sensitivity.append({"horizon": horizon, **_sensitivity(configs, base, k)})
    redundancy_configs = {item["n_neighbors"]: {(pair["left"], pair["right"]): pair["mi"] for pair in item["pairs"]}
                          for item in redundancy["sensitivity"]}
    valid_sessions = sum(row["partition"] == "train" and row["sample_count"] > 0 for row in split["recordings"])
    result = {**{key: p[key] for key in keys}, "lag_version": lag_version, "split_dates": split["dates"],
              "sessions_with_samples": valid_sessions, "configuration": mi["configuration"], "estimator": mi["estimator"],
              "k": k, "leaders": leaders, "rankings": ranking_tables, "agreement": agreement, "top_k": groups,
              "redundancy": {"strongest": strongest, "mean_mi": mean(defined_mi) if defined_mi else None,
                             "defined_pairs": len(defined_mi), "total_pairs": len(pairs)},
              "sensitivity": {"relevance": relevance_sensitivity, "redundancy": _sensitivity(redundancy_configs, base, k)}}
    return {**result, "findings": _findings(result)}


def summary_csv(result: dict) -> Iterator[str]:
    """Lossless long-form CSV; paths identify nested sections and records."""
    def fields(value: object, path: str) -> Iterator[tuple[str, object]]:
        if isinstance(value, dict):
            for key, item in value.items():
                yield from fields(item, f"{path}.{key}")
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                yield from fields(item, f"{path}[{index}]")
        else:
            yield path, value

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(("section", "field", "value"))
    yield "\ufeff" + buffer.getvalue()
    for section, value in result.items():
        for path, item in fields(value, section):
            buffer.seek(0)
            buffer.truncate(0)
            if isinstance(item, str) and item.lstrip().startswith(("=", "+", "-", "@")):
                item = "'" + item
            writer.writerow((section, path, item))
            yield buffer.getvalue()
