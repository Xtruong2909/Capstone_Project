import json
import platform
from collections.abc import Callable
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import MinMaxScaler

from .preprocessing import (
    aggregate,
    clean,
    clip_inputs,
    features,
    integrate,
    partitions,
    targets,
    to_wide,
)

CONFIG = json.loads(Path(__file__).with_name("experiment_config.json").read_text(encoding="utf-8"))
Progress = Callable[[int, str, dict], None]


def prepare(source: dict[str, Path], config: dict, root: Path, progress: Progress) -> tuple:
    grid = pd.date_range(
        config["start"], config["end"], freq=f"{config['bin_seconds']}s", inclusive="left"
    )
    raw = integrate(source, grid, config["detectors"])
    raw.to_csv(root / "data/integrated/mayfly.csv", index=False)
    progress(
        2,
        "Kiểm tra Volume và Occupancy",
        {"rows": len(raw), "columns": len(raw.columns), "timestamps": len(grid)},
    )
    cleaned, quality = clean(raw)
    cleaned.to_csv(root / "data/cleaned/mayfly.csv", index=False)
    progress(
        3,
        "Chuyển sang bảng theo thời gian",
        {"quality": quality, "valid_source_rows": len(raw) - quality["invalid_rows"]},
    )
    wide = to_wide(cleaned, config["detectors"])
    if not wide.index.equals(grid):
        raise RuntimeError("Wide timestamps differ from the source grid")
    wide.to_csv(root / "data/cleaned/wide.csv")
    progress(4, "Tổng hợp theo từng detector", {"variables": wide.columns.tolist()})
    clipped, thresholds = clip_inputs(
        wide, config["validation_start"], config["volume_upper_quantile"]
    )
    matrices = {}
    aggregate_quality = {}
    aggregates = {}
    for name, bins in config["resolutions"].items():
        aggregated = aggregate(clipped, bins)
        aggregated.to_csv(root / f"data/aggregated/{name}.csv")
        valid = aggregated.notna().all(axis=1)
        aggregate_quality[name] = {
            "complete_origins": int(valid.sum()),
            "incomplete_origins": int((~valid).sum()),
        }
        # Independently verify volume conservation on disjoint, fully observed windows.
        volume_cols = wide.columns[::2]
        full_bins = len(wide) // bins
        original_blocks = (
            clipped[volume_cols].to_numpy()[: full_bins * bins].reshape(full_bins, bins, -1)
        )
        np.testing.assert_allclose(
            aggregated[volume_cols].iloc[bins::bins],
            original_blocks[: len(aggregated.iloc[bins::bins])].sum(axis=1),
            equal_nan=True,
        )
        aggregates[name] = aggregated
    progress(
        5,
        "Tạo cửa sổ lịch sử",
        {"aggregate_quality": aggregate_quality, "train_volume_thresholds": thresholds.to_dict()},
    )
    common = np.ones(len(grid), dtype=bool)
    for name, bins in config["resolutions"].items():
        matrix = features(aggregates[name], bins, config["input_steps"])
        common &= np.isfinite(matrix).all(axis=(1, 2))
        matrices[name] = matrix
    progress(
        6,
        "Tính lưu lượng 5 phút tiếp theo",
        {"feature_count": config["input_steps"] * len(wide.columns)},
    )
    y = targets(wide[f"volume_{config['target_detector']}"], config["target_bins"])
    common &= y.notna().to_numpy()
    progress(7, "Chia theo ngày", {"valid_targets": int(y.notna().sum())})
    split_masks = partitions(grid, config)
    sample_counts = []
    split_rows = []
    for name, mask in split_masks.items():
        valid = mask & common
        if not valid.any():
            raise RuntimeError(f"No aligned samples: {name}")
        sample_counts.append(
            {
                "split": name,
                "origins_in_calendar": int(mask.sum()),
                "valid_common": int(valid.sum()),
                "excluded": int((mask & ~common).sum()),
            }
        )
        split_rows.append(
            pd.DataFrame(
                {"forecast_origin": grid[valid], "split": name, "actual": y[valid].to_numpy()}
            )
        )
    pd.concat(split_rows).to_csv(root / "data/splits/forecast_origins.csv", index=False)
    pd.DataFrame(sample_counts).to_csv(root / "results/sample_counts.csv", index=False)
    details = {
        "rows": len(raw),
        "columns": len(raw.columns),
        "timestamps": len(grid),
        "detectors": config["detectors"],
        "valid_source_rows": len(raw) - quality["invalid_rows"],
        "quality": quality,
        "aggregate_quality": aggregate_quality,
        "train_volume_thresholds": thresholds.to_dict(),
    }
    (root / "results/preprocessing.json").write_text(
        json.dumps(details, indent=2), encoding="utf-8"
    )
    progress(
        8,
        "Chuẩn bị huấn luyện",
        {
            "counts": sample_counts,
            "python": platform.python_version(),
            "sklearn": sklearn.__version__,
        },
    )
    return (
        grid,
        y.to_numpy(),
        matrices,
        {name: mask & common for name, mask in split_masks.items()},
        wide.columns.tolist(),
    )


def fit_and_evaluate(config: dict, prepared: tuple, root: Path, progress: Progress) -> None:
    grid, y, matrices, masks, columns = prepared
    metrics = {"validation": [], "test": []}
    train = masks["train"]
    trained = []
    for name, matrix in matrices.items():
        bins = config["resolutions"][name]
        history_seconds = bins * config["input_steps"] * config["bin_seconds"]
        flat = matrix.reshape(len(matrix), -1)
        scaler = MinMaxScaler()
        x_train = scaler.fit_transform(flat[train]).astype(np.float32)
        feature_names = [
            f"{column}_step_{step + 1:02d}"
            for step in range(config["input_steps"])
            for column in columns
        ]
        np.savez(
            root / f"data/features/{name}.npz",
            features=flat[np.logical_or.reduce(list(masks.values()))].astype(np.float32),
            names=feature_names,
        )
        model = RandomForestRegressor(**config["random_forest"])
        progress(8, f"Đang huấn luyện {name}", {"trained": trained})
        start = perf_counter()
        model.fit(x_train, y[train])
        training_seconds = perf_counter() - start
        metadata = {
            "model": name,
            "resolution_seconds": bins * config["bin_seconds"],
            "steps": config["input_steps"],
            "history_minutes": history_seconds / 60,
            "train_samples": len(x_train),
            "features": x_train.shape[1],
            "training_seconds": training_seconds,
        }
        if any(tree.max_features_ != x_train.shape[1] for tree in model.estimators_):
            raise ValueError("RF must consider every feature at each split")
        joblib.dump(
            {
                "model": model,
                "scaler": scaler,
                "metadata": metadata,
                "feature_names": feature_names,
                "config": config,
                "python": platform.python_version(),
                "scikit_learn": sklearn.__version__,
            },
            root / f"models/{name}.joblib",
            compress=3,
        )
        trained.append(metadata)
    for metadata in trained:
        name = metadata["model"]
        progress(9, f"Đánh giá {name}", {"trained": trained})
        bundle = joblib.load(root / f"models/{name}.joblib")
        model, scaler = bundle["model"], bundle["scaler"]
        flat = matrices[name].reshape(len(grid), -1)
        for split, records in metrics.items():
            mask = masks[split]
            start = perf_counter()
            predicted = model.predict(scaler.transform(flat[mask]).astype(np.float32))
            inference_seconds = perf_counter() - start
            error = predicted - y[mask]
            record = {
                **metadata,
                "samples": len(predicted),
                "mae": float(np.abs(error).mean()),
                "rmse": float(np.sqrt(np.square(error).mean())),
                "inference_seconds": inference_seconds,
            }
            records.append(record)
            pd.DataFrame(
                {
                    "forecast_origin": grid[mask],
                    "actual": y[mask],
                    "predicted": predicted,
                    "error": error,
                }
            ).to_csv(
                root / f"results/{split}_predictions_{name.removeprefix('RF_')}.csv", index=False
            )
            pd.DataFrame(records).to_csv(root / f"results/{split}_metrics.csv", index=False)
    progress(10, "Đối chiếu Bảng 1", {"metrics": metrics})


def run(source: dict[str, Path], root: Path, progress: Progress) -> None:
    for folder in (
        "data/integrated",
        "data/cleaned",
        "data/aggregated",
        "data/features",
        "data/splits",
        "models",
        "results",
    ):
        (root / folder).mkdir(parents=True, exist_ok=True)
    fit_and_evaluate(CONFIG, prepare(source, CONFIG, root, progress), root, progress)
    test = pd.read_csv(root / "results/test_metrics.csv")
    paper_url = "https://onlinelibrary.wiley.com/doi/10.1155/2020/7057519"
    paper = pd.DataFrame(
        {
            "model": ["RF_30s", "RF_5min", "RF_15min"],
            "paper_mae": [22.2, 23.8, 28.1],
            "paper_rmse": [31.2, 34.0, 39.9],
        }
    )
    comparison = test[["model", "mae", "rmse"]].merge(paper, on="model", validate="one_to_one")
    for metric in ("mae", "rmse"):
        comparison[f"mndot_{metric}_rank"] = comparison[metric].rank(method="min").astype(int)
        comparison[f"paper_{metric}_rank"] = (
            comparison[f"paper_{metric}"].rank(method="min").astype(int)
        )
        for column in (metric, f"paper_{metric}"):
            comparison[f"{column}_pct_change_vs_30s"] = 100 * (
                comparison[column] / comparison[column].iloc[0] - 1
            )
    comparison.assign(paper_table=1, paper_url=paper_url).to_csv(
        root / "results/comparison_with_paper.csv", index=False
    )
    progress(10, "Hoàn tất", {"comparison": comparison.to_dict("records"), "paper_url": paper_url})
