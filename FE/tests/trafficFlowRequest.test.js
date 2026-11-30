import { test } from 'node:test'
import assert from 'node:assert/strict'
import { requestTrafficFlow, trafficFlowErrorMessage } from '../src/services/trafficFlowRequest.js'
import { prepareFlowBatch } from '../src/hooks/trafficFlowBatch.js'

test('temporary network failure retries once and returns the real result', async () => {
  let attempts = 0
  const result = await requestTrafficFlow(async () => {
    if (++attempts === 1) throw { code: 'ERR_NETWORK' }
    return { crossings: 545 }
  }, undefined, 0)
  assert.equal(result.crossings, 545)
  assert.equal(attempts, 2)
})

test('validation failures are not retried or mistaken for network failures', async () => {
  let attempts = 0
  const error = { response: { status: 422, data: { detail: 'Invalid timestamp' } } }
  await assert.rejects(requestTrafficFlow(async () => { attempts++; throw error }, undefined, 0))
  assert.equal(attempts, 1)
  assert.equal(trafficFlowErrorMessage(error), 'Invalid timestamp')
  assert.match(trafficFlowErrorMessage({ response: { status: 504 } }), /HTTP 504/)
})

test('persistent temporary failure has a bounded retry count', async () => {
  let attempts = 0
  await assert.rejects(requestTrafficFlow(async () => {
    attempts++; throw { response: { status: 503 } }
  }, undefined, 0))
  assert.equal(attempts, 2)
})

test('aborting the retry delay never starts another calculation', async () => {
  const controller = new AbortController()
  let attempts = 0
  const pending = requestTrafficFlow(async () => {
    attempts++; throw { code: 'ERR_NETWORK' }
  }, controller.signal, 100)
  setTimeout(() => controller.abort(), 0)
  await assert.rejects(pending, { name: 'AbortError' })
  assert.equal(attempts, 1)
})

test('retrying failed sessions retains successful values and the original session IDs', () => {
  const sessions = [{ id: 'a' }, { id: 'b' }]
  const result = { total_crossings: 42 }
  const previous = [{ session: sessions[0], status: 'complete', result },
    { session: sessions[1], status: 'error', error: 'network' }]
  const entries = prepareFlowBatch(sessions, previous, true)
  assert.equal(entries[0].result, result)
  assert.equal(entries[0].status, 'complete')
  assert.deepEqual(entries[1], { session: sessions[1], status: 'pending' })
  assert.equal(previous[1].status, 'error')
  assert.ok(prepareFlowBatch(sessions, previous, false).every((row) => row.status === 'pending'))
})
