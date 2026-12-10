const MODELS = ['RANDOM_FOREST', 'PERSISTENCE', 'HISTORICAL_AVERAGE']
const HORIZONS = [1, 3, 5]
const FINAL_POLICY = 'frozen validation selection; refit Train + Validation; final Test evaluation'

// Only live final-Test results matching the fixed cohort may enter the macro.
// Missing batches/methods fail closed: never substitute a best-Test manual run.
export function buildResearchStatistics(manifest, records) {
  if (!manifest.length || records.length !== manifest.length
    || new Set(manifest.map((entry) => entry.group_id)).size !== manifest.length) {
    throw new Error('Danh sách Validation Study không đầy đủ hoặc trùng batch.')
  }
  const batches = []
  const experiments = manifest.map((entry, index) => {
    const { experiment, split } = records[index]
    const invalid = () => new Error(`${entry.group_name}: kết quả không khớp Test cuối của Validation Study được chỉ định.`)
    if (experiment?.experiment_id !== entry.experiment_id || experiment.group_id !== entry.group_id
      || experiment.split_id !== entry.split_id || experiment.status !== 'COMPLETED'
      || experiment.evaluation_subset !== 'TEST' || experiment.evaluation_policy !== FINAL_POLICY
      || split?.split_id !== entry.split_id || split.feature_generation_id !== entry.feature_generation_id
      || split.status !== 'COMPLETED' || split.shuffle !== false || split.split_strategy !== 'DAY_BASED'
      || split.leakage_check?.has_leakage !== false || !split.test_sessions?.length
      || split.test_sessions.length !== entry.session_count
      || !Number.isInteger(split.test_sample_count) || split.test_sample_count < 1) throw invalid()
    const common = { ...entry, experiment_name: experiment.experiment_name, created_at: experiment.created_at }
    for (const horizon of HORIZONS) {
      for (const model of MODELS) {
        const metric = experiment.performance_by_model_and_horizon?.[model]?.[String(horizon)]
        if (!metric || !Number.isFinite(metric.mae) || metric.mae < 0
          || !Number.isFinite(metric.rmse) || metric.rmse < 0
          || metric.sample_count !== split.test_sample_count) throw invalid()
        batches.push({ ...common, horizon, model_type: model, ...metric })
      }
    }
    return common
  })
  return { experiments, batches }
}

export function filterResearchStatistics(cohort, filters = {}) {
  if (!cohort) return null
  const selected = cohort.experiments.filter((entry) => (!filters.group_id || entry.group_id === filters.group_id)
    && (!filters.experiment_id || entry.experiment_id === filters.experiment_id))
  const ids = new Set(selected.map((entry) => entry.experiment_id))
  const batches = cohort.batches.filter((row) => ids.has(row.experiment_id)
    && (!filters.model_type || row.model_type === filters.model_type)
    && (!filters.horizon || row.horizon === Number(filters.horizon)))
  const summary = []
  for (const horizon of HORIZONS) {
    for (const model of MODELS) {
      const rows = batches.filter((row) => row.horizon === horizon && row.model_type === model)
      if (!rows.length) continue
      summary.push({ horizon, model_type: model, batch_count: rows.length,
        session_count: rows.reduce((sum, row) => sum + row.session_count, 0),
        sample_count: rows.reduce((sum, row) => sum + row.sample_count, 0),
        mae: rows.reduce((sum, row) => sum + row.mae, 0) / rows.length,
        rmse: rows.reduce((sum, row) => sum + row.rmse, 0) / rows.length })
    }
  }
  return { ...cohort, selected_experiments: selected, batches, summary,
    batch_count: selected.length, experiment_count: selected.length,
    session_count: selected.reduce((sum, entry) => sum + entry.session_count, 0) }
}
