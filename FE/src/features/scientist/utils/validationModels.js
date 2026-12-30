const RF = { n_estimators: 100, max_depth: 10, min_samples_leaf: 2, min_samples_split: 5, max_features: 1.0, bootstrap: true, random_state: 42 }
const XGB = { n_estimators: 100, max_depth: 4, learning_rate: 0.1, min_child_weight: 1, subsample: 1, colsample_bytree: 1, random_state: 42 }

const LGBM = { n_estimators: 100, max_depth: 4, num_leaves: 15, learning_rate: 0.1, min_child_samples: 5, subsample: 1, colsample_bytree: 1, random_state: 42 }

export const validationModels = {
  RANDOM_FOREST: {
    label: 'Random Forest', base: RF,
    fields: [
      ['n_estimators', 'Số cây', 1, 1000, 1],
      ['max_depth', 'Độ sâu', 1, 100, 1],
      ['min_samples_leaf', 'Mẫu / lá', 1, 100000, 1],
      ['min_samples_split', 'Mẫu / chia', 2, 100000, 1],
    ],
    candidates: () => [
      ...[50, 100, 200].flatMap((n) => [5, 10, 15].map((depth) => ({ ...RF, n_estimators: n, max_depth: depth }))),
      ...[1, 4].map((leaf) => ({ ...RF, min_samples_leaf: leaf })),
      ...[2, 10].map((split) => ({ ...RF, min_samples_split: split })),
      ...[300, 500].map((n) => ({ ...RF, n_estimators: n })),
    ],
  },
  LIGHTGBM: {
    label: 'LightGBM', base: LGBM,
    fields: [
      ['n_estimators', 'Số cây', 1, 1000, 1],
      ['max_depth', 'Độ sâu', 1, 16, 1],
      ['num_leaves', 'Số lá tối đa', 2, (row) => Math.min(256, 2 ** row.max_depth), 1],
      ['learning_rate', 'Tốc độ học', 0.001, 1, 'any'],
      ['min_child_samples', 'Mẫu tối thiểu / lá', 1, 100000, 1],
      ['subsample', 'Tỷ lệ lấy mẫu', 0.001, 1, 'any'],
      ['colsample_bytree', 'Tỷ lệ lấy đặc trưng', 0.001, 1, 'any'],
    ],
    candidates: () => [
      ...[50, 100, 200].flatMap((n) => [2, 4, 6].map((depth) => ({
        ...LGBM, n_estimators: n, max_depth: depth, num_leaves: Math.min(31, 2 ** depth - 1),
      }))),
      ...[0.03, 0.2].map((rate) => ({ ...LGBM, learning_rate: rate })),
      ...[2, 10].map((samples) => ({ ...LGBM, min_child_samples: samples })),
      { ...LGBM, subsample: 0.8 }, { ...LGBM, colsample_bytree: 0.8 },
    ],
  },
  XGBOOST: {
    label: 'XGBoost', base: XGB,
    fields: [
      ['n_estimators', 'Số cây', 1, 1000, 1],
      ['max_depth', 'Độ sâu', 1, 16, 1],
      ['learning_rate', 'Tốc độ học', 0.001, 1, 'any'],
      ['min_child_weight', 'Trọng số nút con tối thiểu', 0, 1000, 'any'],
      ['subsample', 'Tỷ lệ lấy mẫu', 0.001, 1, 'any'],
      ['colsample_bytree', 'Tỷ lệ lấy đặc trưng', 0.001, 1, 'any'],
    ],
    candidates: () => [
      ...[50, 100, 200].flatMap((n) => [2, 4, 6].map((depth) => ({ ...XGB, n_estimators: n, max_depth: depth }))),
      ...[0.03, 0.2].map((rate) => ({ ...XGB, learning_rate: rate })),
      ...[3, 5].map((weight) => ({ ...XGB, min_child_weight: weight })),
      { ...XGB, subsample: 0.8 }, { ...XGB, colsample_bytree: 0.8 },
    ],
  },
}
