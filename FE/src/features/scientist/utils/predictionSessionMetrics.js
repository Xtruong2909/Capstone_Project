// Calculate from unrounded predictions, separately for each model and horizon.
export function predictionSessionMetrics(predictions) {
  const totals = new Map()
  for (const row of predictions) {
    if (!row.model || row.actual_traffic_flow == null || row.predicted_traffic_flow == null) continue
    const actual = Number(row.actual_traffic_flow)
    const predicted = Number(row.predicted_traffic_flow)
    const horizon = Number(row.horizon_minutes ?? row.forecast_horizon)
    if (!Number.isFinite(actual) || !Number.isFinite(predicted) || ![1, 3, 5].includes(horizon)) continue
    const key = `${row.model}:${horizon}`
    const total = totals.get(key) || { model: row.model, horizon, count: 0, absolute: 0, squared: 0 }
    const error = predicted - actual
    total.count++
    total.absolute += Math.abs(error)
    total.squared += error ** 2
    totals.set(key, total)
  }
  const metrics = {}
  for (const total of totals.values()) {
    metrics[total.model] ??= {}
    metrics[total.model][total.horizon] = {
      mae: total.absolute / total.count,
      rmse: Math.sqrt(total.squared / total.count),
      sample_count: total.count,
    }
  }
  return metrics
}
