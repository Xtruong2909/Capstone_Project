import sys
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "BE"))
from app.services.mayfly.pipeline import CONFIG  # noqa: E402
from app.services.mayfly.preprocessing import aggregate, clip_inputs, features, partitions, targets  # noqa: E402


class LeakageTests(unittest.TestCase):
    def test_half_open_windows_and_missing_bins(self) -> None:
        volume = pd.Series(np.arange(50, dtype=float))
        wide = pd.DataFrame({"volume_940": volume, "occupancy_940": volume})
        aggregates = aggregate(wide, 3)
        x = features(aggregates, 3, 2)
        np.testing.assert_allclose(x[20], [[45, 15], [54, 18]])
        self.assertEqual(targets(volume, 10).iloc[20], sum(range(20, 30)))
        changed = wide.copy()
        changed.loc[20:] = 999
        np.testing.assert_allclose(features(aggregate(changed, 3), 3, 2)[20], x[20])
        wide.iloc[18] = np.nan
        self.assertTrue(np.isnan(features(aggregate(wide, 3), 3, 2)[20]).any())
        volume.iloc[23] = np.nan
        self.assertTrue(np.isnan(targets(volume, 10).iloc[20]))

    def test_partition_target_end(self) -> None:
        grid = pd.date_range("2016-04-16 23:55", periods=12, freq="30s")
        masks = partitions(grid, CONFIG)
        self.assertTrue(masks["train"][0])
        self.assertFalse(masks["train"][1:11].any())
        self.assertTrue(masks["validation"][10:].all())

    def test_clipping_fits_only_train(self) -> None:
        wide = pd.DataFrame({"volume_940": [5., 10., 999.], "occupancy_940": [4., 6., 8.]},
                            index=pd.date_range("2016-04-15", periods=3))
        clipped, caps = clip_inputs(wide, "2016-04-17", 1)
        self.assertEqual(caps["volume_940"], 10)
        self.assertEqual(clipped.iloc[2]["volume_940"], 10)
        self.assertEqual(clipped.iloc[2]["occupancy_940"], 8)

    def test_real_saved_outputs_share_origin_and_actual(self) -> None:
        origins = pd.read_csv(ROOT / "data/splits/forecast_origins.csv")
        raw_wide = pd.read_csv(ROOT / "data/cleaned/wide.csv", parse_dates=["timestamp"]).set_index("timestamp")
        expected = targets(raw_wide["volume_940"], CONFIG["target_bins"])
        for model in CONFIG["resolutions"]:
            suffix = model.removeprefix("RF_")
            for split in ("validation", "test"):
                prediction = pd.read_csv(ROOT / f"results/{split}_predictions_{suffix}.csv")
                sample = origins.loc[origins["split"] == split]
                self.assertEqual(prediction.forecast_origin.tolist(), sample.forecast_origin.tolist())
                np.testing.assert_equal(prediction.actual.to_numpy(), expected.loc[pd.to_datetime(sample.forecast_origin)].to_numpy())
            model_bundle = joblib.load(ROOT / f"models/{model}.joblib")
            artifact = np.load(ROOT / f"data/features/{model}.npz")
            train_features = artifact["features"][origins["split"].eq("train")]
            self.assertEqual(len(model_bundle["model"].estimators_), 100)
            self.assertGreater(model_bundle["model"].estimators_[0].tree_.node_count, 1)
            self.assertEqual(model_bundle["model"].get_params()["max_features"], 1.0)
            self.assertIsInstance(CONFIG["random_forest"]["max_features"], float)
            self.assertTrue(all(tree.max_features_ == 200 for tree in model_bundle["model"].estimators_))
            self.assertEqual(train_features.shape[1], 200)
            scaler = model_bundle["scaler"]
            np.testing.assert_allclose(scaler.data_min_, train_features.min(axis=0))
            np.testing.assert_allclose(scaler.data_max_, train_features.max(axis=0))
            self.assertEqual(scaler.n_samples_seen_, len(train_features))


if __name__ == "__main__":
    unittest.main()
