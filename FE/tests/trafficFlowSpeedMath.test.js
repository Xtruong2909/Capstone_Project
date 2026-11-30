import { test } from 'node:test'
import assert from 'node:assert/strict'
import { crossingSpeed, summarizeCrossingSpeed } from '../src/services/trafficFlowSpeedMath.js'

test('session average weights by speed samples, never by minutes', () => {
  const result = summarizeCrossingSpeed([
    { mean_speed_kmh: 10, speed_sample_count: 1 },
    { mean_speed_kmh: 30, speed_sample_count: 9 },
    { mean_speed_kmh: null, speed_sample_count: 0 },
  ], 'both')
  assert.equal(result.meanSpeed, 28)
  assert.equal(result.speedSamples, 10)
})
test('direction selection uses the corresponding speed samples', () => {
  const row = { mean_speed_kmh: 30, speed_sample_count: 3,
    a_to_b_mean_speed_kmh: 20, a_to_b_speed_sample_count: 2,
    b_to_a_mean_speed_kmh: 50, b_to_a_speed_sample_count: 1 }
  assert.equal(crossingSpeed(row, 'forward').meanSpeed, 20)
  assert.equal(crossingSpeed(row, 'reverse').meanSpeed, 50)
  assert.equal(crossingSpeed(row, 'both').meanSpeed, 30)
})
test('missing speed remains missing; a valid zero is still a measurement', () => {
  assert.deepEqual(summarizeCrossingSpeed([{}], 'both'), { meanSpeed: null, speedSamples: 0 })
  assert.deepEqual(crossingSpeed({ mean_speed_kmh: 0, speed_sample_count: 1 }, 'both'), { meanSpeed: 0, speedSamples: 1 })
  assert.deepEqual(crossingSpeed({ mean_speed_kmh: NaN, speed_sample_count: 1 }, 'both'), { meanSpeed: null, speedSamples: 0 })
})
