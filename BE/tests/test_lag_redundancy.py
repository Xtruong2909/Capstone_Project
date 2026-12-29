import numpy as np
import pytest

from app.services.lag_pearson_service import MutualInformationPair
from app.services.lag_redundancy_service import analyze_train_redundancy, top_k_redundancy


def test_train_redundancy_is_symmetric_excludes_duplicate_pairs_and_detects_dependencies() -> None:
    rng = np.random.default_rng(37)
    x = rng.uniform(-1, 1, 200)
    noise = rng.normal(0, .005, len(x))
    samples = [{"session_id": "train", "lags": [float(a), float(-a), float(a * a + e), 3, None]}
               for a, e in zip(x, noise, strict=True)]
    samples += [{"session_id": key, "lags": [10, 10, 10, 10, 10]} for key in ("validation", "test")]
    data = analyze_train_redundancy(samples, {"train"}, 5, [])
    assert data == analyze_train_redundancy(samples, {"train"}, 5, [])
    matrix = data["matrix"]
    assert data["sample_count"] == 200
    assert np.asarray(matrix, dtype=object).shape == (5, 5)
    assert len({(pair["left"], pair["right"]) for pair in data["pairs"] if pair["left"] < pair["right"]}) == len(data["pairs"]) == 10
    assert all(matrix[i][j] == matrix[j][i] for i in range(5) for j in range(5))
    assert matrix[0][0] == {"pearson": 1, "spearman": 1, "mi": None, "n": 200}
    assert matrix[0][1]["pearson"] == pytest.approx(-1)
    assert matrix[0][1]["spearman"] == pytest.approx(-1)
    assert abs(matrix[0][2]["pearson"]) < .25 and matrix[0][2]["mi"] > .7
    assert matrix[0][3] == {"pearson": None, "spearman": None, "mi": 0, "n": 200}
    assert matrix[0][4] == {"pearson": None, "spearman": None, "mi": None, "n": 0}
    assert data["pairs"][0]["ranks"]["pearson"] == 1


def test_mi_uses_mean_of_both_directions_and_neighbor_sample_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_value(pair: MutualInformationPair, k: int, *, reverse: bool = False) -> float | None:
        if pair.n <= k:
            return None
        return 4.0 if reverse else 2.0

    monkeypatch.setattr(MutualInformationPair, "value", fake_value)
    samples = [{"session_id": "train", "lags": [i, i * 2]} for i in range(5)]
    data = analyze_train_redundancy(samples, {"train"}, 2, [])
    assert data["matrix"][0][1] == data["matrix"][1][0]
    assert data["matrix"][0][1]["pearson"] == pytest.approx(1)
    assert data["matrix"][0][1]["mi"] == 3.0
    assert [group["pairs"][0]["mi"] for group in data["sensitivity"]] == [3.0, None, None]
    assert [group["pairs"][0]["rank"] for group in data["sensitivity"]] == [1, None, None]


def test_top_k_averages_use_only_off_diagonal_pairs_and_keep_undefined_out() -> None:
    a = {"mi": .8, "pearson": -.6, "spearman": -.4}
    b = {"mi": .2, "pearson": .2, "spearman": None}
    c = {"mi": None, "pearson": None, "spearman": .8}
    matrix = [[{}, a, b], [a, {}, c], [b, c, {}]]
    rankings = [{"horizon": 1, "lags": [{"lag": i} for i in (2, 1, 3)]},
                {"horizon": 5, "lags": [{"lag": 3}]}]
    group_a, group_b, insufficient, _ = top_k_redundancy(matrix, rankings)
    assert group_a["lags"] == [2, 1] and group_a["pair_count"] == 1
    assert group_a["averages"] == {"mi": .8, "pearson": .6, "spearman": .4}
    assert group_b["pair_count"] == 3 and group_b["defined_pairs"] == {"mi": 2, "pearson": 2, "spearman": 2}
    assert group_b["averages"] == pytest.approx({"mi": .5, "pearson": .4, "spearman": .6})
    assert insufficient["pair_count"] == 0 and insufficient["averages"]["mi"] is None
