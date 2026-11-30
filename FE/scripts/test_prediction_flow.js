import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import { test } from 'node:test'

const settle = () => new Promise(resolve => setImmediate(resolve))

function hookHarness(source, services, name) {
  const slots = [], effects = []
  let cursor = 0, effectCursor = 0
  const context = vm.createContext({
    ...services, extractErrorMessage: error => error.message,
    useState: initial => {
      const i = cursor++
      if (!(i in slots)) slots[i] = typeof initial === 'function' ? initial() : initial
      return [slots[i], value => { slots[i] = typeof value === 'function' ? value(slots[i]) : value }]
    },
    useCallback: (callback, deps) => {
      const i = cursor++, key = JSON.stringify(deps)
      if (slots[i]?.key !== key) slots[i] = { key, callback }
      return slots[i].callback
    },
    useEffect: (callback, deps) => {
      const i = effectCursor++, key = JSON.stringify(deps)
      if (effects[i]?.key === key) return
      effects[i]?.cleanup?.()
      effects[i] = { key, cleanup: callback() }
    },
  })
  vm.runInContext(source.replace(/^import .*$/gm, '').replaceAll('export function', 'function'), context)
  return (...args) => {
    cursor = 0; effectCursor = 0
    return context[name](...args)
  }
}

test('prediction rejects legacy models and previews the aggregation saved with the selected flow model', async () => {
  const source = fs.readFileSync(new URL('../src/hooks/useScienceWorkflow.js', import.meta.url), 'utf8')
  const start = source.indexOf('export function useSciencePrediction(')
  const end = source.indexOf('export function useScienceExperiments(', start)
  const measurement = 'line_crossings_per_minute'
  const latest = { session_id: 's1', dataset_file_id: 'f1', aggregation_id: 'latest-flow', measurement, lag_features: { lag_1: 50 } }
  const modelSession = { ...latest, aggregation_id: 'model-flow', lag_features: { lag_1: 12 } }
  const modelOnlySession = { ...modelSession, session_id: 's2' }
  let releaseOtherModel
  const render = hookHarness(source.slice(start, end), {
    dataScienceService: {
      listPredictionExperiments: async () => [
        { experiment_id: 'legacy', dataset_file_ids: ['f1'], prediction_eligible: true },
        ...['flow', 'other-flow'].map(experiment_id => ({ experiment_id, dataset_file_ids: ['f1'], prediction_eligible: true, measurement })),
      ],
      listForecasts: async () => ({ forecasts: [] }),
    },
    loadAllPredictionSessions: async ({ experimentId }) => experimentId === 'other-flow'
      ? new Promise(resolve => { releaseOtherModel = resolve })
      : experimentId ? [modelSession, modelOnlySession] : [latest],
  }, 'useSciencePrediction')

  render('f1'); await settle()
  let state = render('f1')
  assert.deepEqual(Array.from(state.experiments, row => row.experiment_id), ['flow', 'other-flow'])
  assert.equal(state.sessions[0].aggregation_id, 'latest-flow')
  state.setSessionIds(['s1'])
  state.setExperimentId('flow')
  state = render('f1')
  assert.equal(state.sessions.length, 0, 'Do not display unrelated latest aggregation while checking model')
  await settle()
  state = render('f1')
  assert.equal(state.sessions[0].aggregation_id, 'model-flow')
  assert.equal(state.sessions[0].lag_features.lag_1, 12)
  assert.deepEqual(Array.from(state.compatibleSessionIds), ['s1', 's2'])
  assert.equal(state.sessions[1].session_id, 's2', 'Include valid model sessions even when absent from the latest aggregation')

  state.setExperimentId('other-flow')
  state = render('f1')
  assert.equal(state.sessions.length, 0)
  assert.equal(state.compatibleSessionIds, null)
  releaseOtherModel([{ ...latest, aggregation_id: 'other-model-flow' }])
  await settle()
  state = render('f1')
  assert.equal(state.sessions[0].aggregation_id, 'other-model-flow')
  state = render('f2')
  assert.equal(state.experimentId, '')
  assert.equal(state.compatibleSessionIds, null, 'Compatibility must not carry across datasets')
})

test('prediction preview rejects area-count responses and accepts verified flow', async () => {
  const source = fs.readFileSync(new URL('../src/hooks/usePredictionSessionAggregation.js', import.meta.url), 'utf8')
  const render = hookHarness(source, {
    dataScienceService: { getAggregation: async id => ({
      measurement: id === 'area' ? 'area_vehicle_count' : 'line_crossings_per_minute',
      data: [{ traffic_flow: 12, vehicle_count: 1000 }],
    }) },
  }, 'usePredictionSessionAggregation')
  render('area', 's1'); await settle()
  let state = render('area', 's1')
  assert.equal(state.result, null)
  assert.match(state.error, /chưa có Traffic Flow/)
  render('flow', 's1'); await settle()
  state = render('flow', 's1')
  assert.equal(state.error, '')
  assert.equal(state.result.data[0].traffic_flow, 12)
})
