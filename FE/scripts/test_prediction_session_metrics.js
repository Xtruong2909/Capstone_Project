import assert from 'node:assert/strict'
import { predictionSessionMetrics } from '../src/features/scientist/utils/predictionSessionMetrics.js'

const predictions = [
  { session_id: 'first', model: 'RANDOM_FOREST', horizon_minutes: 1, actual_traffic_flow: 10, predicted_traffic_flow: 10.25 },
  { session_id: 'first', model: 'RANDOM_FOREST', horizon_minutes: 1, actual_traffic_flow: 10, predicted_traffic_flow: 10.75 },
  { session_id: 'first', model: 'PERSISTENCE', horizon_minutes: 1, actual_traffic_flow: 10, predicted_traffic_flow: 12 },
  { session_id: 'first', model: 'RANDOM_FOREST', horizon_minutes: 3, actual_traffic_flow: 10, predicted_traffic_flow: 6 },
  { session_id: 'second', model: 'RANDOM_FOREST', horizon_minutes: 1, actual_traffic_flow: 10, predicted_traffic_flow: 100 },
  { session_id: 'first', model: 'RANDOM_FOREST', horizon_minutes: 1, actual_traffic_flow: null, predicted_traffic_flow: 5 },
  { session_id: 'first', model: 'RANDOM_FOREST', horizon_minutes: 1, actual_traffic_flow: 5, predicted_traffic_flow: 'invalid' },
]
const first = predictionSessionMetrics(predictions.filter(row => row.session_id === 'first'))
assert.equal(first.RANDOM_FOREST[1].mae, 0.5)
assert.equal(first.RANDOM_FOREST[1].rmse, Math.sqrt(0.3125))
assert.equal(first.RANDOM_FOREST[1].sample_count, 2)
assert.equal(first.PERSISTENCE[1].mae, 2)
assert.equal(first.RANDOM_FOREST[3].rmse, 4)
const second = predictionSessionMetrics(predictions.filter(row => row.session_id === 'second'))
assert.equal(second.RANDOM_FOREST[1].mae, 90)
assert.deepEqual(predictionSessionMetrics([]), {})
console.log('Session metrics preserve precision, isolate models/horizons and skip missing predictions')
