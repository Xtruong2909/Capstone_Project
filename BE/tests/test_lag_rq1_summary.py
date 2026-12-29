import csv
import io

import pytest

from app.services.lag_rq1_summary_service import compare_ranks, summarize_rq1, summary_csv


def inputs() -> tuple[dict, dict]:
    metadata = {"split_id": "split-a", "dataset_id": "dataset-a", "lags": [1, 2], "horizons": [1, 3],
                "train_dates": ["2018-10-24"], "sample_count": 4, "session_count": 2}
    configuration = {"n_neighbors": 3, "discrete_features": False, "random_state": 42}
    mi_ranks = [{"horizon": 1, "lags": [{"lag": 1, "mi": .8}, {"lag": 2, "mi": .4}]},
                {"horizon": 3, "lags": [{"lag": 2, "mi": .6}, {"lag": 1, "mi": .2}]}]
    saved = {method: {**metadata, "rankings": [
        {"horizon": row["horizon"], "lags": [{"lag": item["lag"], method: item["mi"]} for item in row["lags"]]}
        for row in mi_ranks]} for method in ("pearson", "spearman", "mi")}
    saved["mi"].update(estimator="mutual_info_regression", configuration=configuration, sensitivity=[
        {"n_neighbors": 3, "matrix": [[{"mi": .8}, {"mi": .2}], [{"mi": .4}, {"mi": .6}]]},
        {"n_neighbors": 5, "matrix": [[{"mi": .2}, {"mi": None}], [{"mi": .5}, {"mi": None}]]},
    ])
    pair = {"left": 1, "right": 2, "mi": .25, "pearson": -.5, "spearman": .6,
            "n": 4, "ranks": {"pearson": 1, "spearman": 1, "mi": 1}}
    saved["redundancy"] = {**metadata, "configuration": configuration, "lag_version": "job-a", "pairs": [pair],
        "sensitivity": [{"n_neighbors": 3, "pairs": [pair]}, {"n_neighbors": 5, "pairs": [{**pair, "mi": None}]}],
        "top_k": [{"horizon": h, "k": 2, "lags": order, "pair_count": 1,
                   "averages": {"mi": .25, "pearson": .5, "spearman": .6},
                   "defined_pairs": {"mi": 1, "pearson": 1, "spearman": 1}}
                  for h, order in ((1, [1, 2]), (3, [2, 1]))]}
    split = {"dates": {"2018-10-24": "train"}, "recordings": [
        {"partition": "train", "sample_count": 4}, {"partition": "train", "sample_count": 0},
        {"partition": "validation", "sample_count": 80}, {"partition": "test", "sample_count": 100},
    ]}
    return saved, split


def test_rank_similarity_matches_and_handles_incomplete_top_k() -> None:
    result = compare_ranks([1, 2, 3], [2, 1, 4, 3], 2)
    assert result["common"] == 3 and result["same_leader"] is False
    assert result["spearman"] == pytest.approx(.5)
    assert result["jaccard"] == 1 and result["match_rate"] == 0
    assert compare_ranks([1, 2, 3], [1, 3, 2], 2)["jaccard"] == pytest.approx(1 / 3)
    assert compare_ranks([1], [1], 2)["spearman"] is None
    assert compare_ranks([1], [1], 2)["jaccard"] is None


def test_summary_leaders_top_k_and_sensitivity_use_saved_train_values() -> None:
    saved, split = inputs()
    first = summarize_rq1(saved, split, "job-a", 1)
    assert [row["agreement"] for row in first["leaders"]] == [3, 3]
    assert first["sessions_with_samples"] == 1 and first["sample_count"] == 4
    assert first["top_k"][0]["averages"]["mi"] is None and first["top_k"][0]["pair_count"] == 0
    assert first["top_k"][0]["mi_relevance"] == .8
    assert first["rankings"]["mi"]["similarity"][0]["spearman"] == pytest.approx(-1)
    assert first["sensitivity"]["relevance"][0]["configs"][1]["same_leader"] is False
    assert first["sensitivity"]["relevance"][0]["rows"][0]["std"] == pytest.approx(.3)
    assert first["sensitivity"]["redundancy"]["rows"][0]["std"] is None
    saved["spearman"]["rankings"][0]["lags"].reverse()
    second = summarize_rq1(saved, split, "job-a", 2)
    assert second["leaders"][0]["agreement"] == 2
    assert second["top_k"][0]["mi_relevance"] == pytest.approx(.6)
    assert second["top_k"][0]["averages"]["mi"] == .25
    assert second["redundancy"]["total_pairs"] == 1
    assert "thay đổi theo Horizon" in second["findings"][0]
    assert "1/2" in second["findings"][1]


def test_summary_retains_saved_tie_order_and_handles_no_rank_change() -> None:
    saved, split = inputs()
    for method in ("pearson", "spearman", "mi"):
        rankings = saved[method]["rankings"]
        rankings[0]["lags"][1][method] = rankings[0]["lags"][0][method]
        rankings[1]["lags"] = rankings[0]["lags"]
    result = summarize_rq1(saved, split, "job-a", 1)
    assert all(row["leaders"]["mi"]["lag"] == 1 for row in result["leaders"])
    assert "tất cả Horizon" in result["findings"][0]
    assert "Không thấy" in result["findings"][2]
    assert result["rankings"]["mi"]["similarity"][0]["spearman"] == pytest.approx(1)


def test_summary_refuses_mismatched_split_and_exports_csv_safely() -> None:
    saved, split = inputs()
    saved["mi"]["split_id"] = "split-b"
    with pytest.raises(ValueError, match="incompatible_analysis"):
        summarize_rq1(saved, split, "job-a", 1)
    text = "".join(summary_csv({"dataset": "=1+1", "matrix": [[None, -.8]]})).lstrip("\ufeff")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows[0]["value"] == "'=1+1"
    assert rows[-1] == {"section": "matrix", "field": "matrix[0][1]", "value": "-0.8"}
