import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import { RESEARCH_STUDIES } from '../src/features/admin/utils/researchStudyManifest.js'
import { buildResearchStatistics, filterResearchStatistics } from '../src/features/admin/utils/researchStatistics.js'

const manifest = [1, 2].map((id) => ({ group_id: `b${id}`, group_name: `Batch ${id}`,
  experiment_id: `e${id}`, study_id: `v${id}`, split_id: `s${id}`,
  feature_generation_id: `g${id}`, session_count: id, test_previously_used: true }))
const records = manifest.map((entry, index) => ({
  experiment: { ...entry, experiment_name: `Final ${index}`, status: 'COMPLETED', evaluation_subset: 'TEST',
    evaluation_policy: 'frozen validation selection; refit Train + Validation; final Test evaluation',
    performance_by_model_and_horizon: Object.fromEntries(['RANDOM_FOREST', 'PERSISTENCE', 'HISTORICAL_AVERAGE'].map((model, mi) => [model,
      Object.fromEntries([1, 3, 5].map((h) => [h, { mae: (index ? 8 : 2) + mi,
        rmse: (index ? 9 : 3) + mi, sample_count: index ? 100 : 1 }]))])) },
  split: { split_id: entry.split_id, feature_generation_id: entry.feature_generation_id,
    status: 'COMPLETED', split_strategy: 'DAY_BASED', shuffle: false, leakage_check: { has_leakage: false },
    test_sessions: Array(entry.session_count).fill({}), test_sample_count: index ? 100 : 1 },
}))
const cohort = buildResearchStatistics(manifest, records)
const all = filterResearchStatistics(cohort)
assert.equal(all.summary.length, 9)
assert.equal(all.batch_count, 2)
assert.equal(all.session_count, 3) // not counted again for each model/horizon
const rf = all.summary.find((row) => row.model_type === 'RANDOM_FOREST' && row.horizon === 1)
assert.equal(rf.mae, 5) // equal batch weights, not weighted by 1 vs 100 samples
assert.equal(rf.rmse, 6) // mean RMSE, not sqrt(mean RMSE squared)
assert.equal(rf.sample_count, 101)
const filtered = filterResearchStatistics(cohort, { group_id: 'b2', model_type: 'HISTORICAL_AVERAGE', horizon: '3' })
assert.equal(filtered.summary.length, 1)
assert.equal(filtered.summary[0].mae, 10)
assert.equal(filtered.experiments.length, 2) // options retain the fixed cohort
assert.equal(filterResearchStatistics(cohort, { group_id: 'b1', experiment_id: 'e2' }).summary.length, 0)
assert.equal(filterResearchStatistics(null), null)
assert.throws(() => buildResearchStatistics(manifest, records.slice(1)))
assert.throws(() => buildResearchStatistics([manifest[0], manifest[0]], records))
for (const mutate of [
  (r) => { r.experiment.evaluation_subset = 'VALIDATION' },
  (r) => { r.experiment.evaluation_policy = 'persisted-lag-feature-split; test set is evaluation-only' },
  (r) => { r.experiment.experiment_id = 'a-better-test-run' },
  (r) => { r.experiment.group_id = 'other-batch' },
  (r) => { r.split.feature_generation_id = 'other-line-generation' },
  (r) => { r.split.leakage_check.has_leakage = true },
  (r) => { r.split.test_sessions = [] },
  (r) => { r.experiment.performance_by_model_and_horizon.PERSISTENCE['1'].sample_count = 8 },
  (r) => { r.experiment.performance_by_model_and_horizon.RANDOM_FOREST['3'].mae = NaN },
  (r) => { delete r.experiment.performance_by_model_and_horizon.HISTORICAL_AVERAGE },
]) {
  const invalid = structuredClone(records)
  mutate(invalid[0])
  assert.throws(() => buildResearchStatistics(manifest, invalid), /Batch 1/)
}
assert.equal(RESEARCH_STUDIES.length, 10)
assert.equal(new Set(RESEARCH_STUDIES.map((entry) => entry.group_id)).size, 10)
assert.ok(RESEARCH_STUDIES.every((entry) => entry.test_previously_used === true))
assert.equal(RESEARCH_STUDIES.reduce((sum, entry) => sum + entry.session_count, 0), 49)

// Existing authenticated GETs only; a failed API read must not load manual best-Test results.
const serviceSource = fs.readFileSync(new URL('../src/services/researchStatisticsService.js', import.meta.url), 'utf8')
  .replace(/^import .*\r?\n/gm, '').replace('import.meta.env.VITE_API_BASE_URL', "'/api/v1'")
  .replace('export const researchStatisticsService', 'globalThis.service')
const calls = []
const context = vm.createContext({ RESEARCH_STUDIES: manifest, buildResearchStatistics,
  apiClient: { async get(url, options) {
    calls.push([url, options])
    const index = url.endsWith('e1') || url.endsWith('s1') ? 0 : 1
    return { data: url.includes('model-training') ? records[index].experiment : records[index].split }
  } } })
vm.runInContext(serviceSource, context)
const signal = new AbortController().signal
assert.equal((await context.service.getCohort({}, signal)).batches.length, 18)
assert.equal(calls.length, 4)
assert.ok(calls.every(([, options]) => options.signal === signal && options.baseURL === '/api'))
context.apiClient.get = async () => { throw new Error('403 forbidden') }
await assert.rejects(context.service.getCohort({}, signal), /403 forbidden/)
console.log('Research statistics: fixed final-Test cohort, equal-weight macro, filters, provenance and fail-closed API reads passed')
