import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const source = fs.readFileSync(new URL('../src/hooks/useAdminExperimentStatistics.js', import.meta.url), 'utf8')
  .replace(/^import .*\r?\n/gm, '').replace('export function', 'function')
const data = {
  experiments: [
    { experiment_id: 'e1', group_id: 'b1', group_name: 'Batch 01' },
    { experiment_id: 'e2', group_id: 'b2', group_name: 'Batch 02' },
  ],
  items: [{ session_id: 's1' }], batches: Array.from({ length: 9 }, (_, i) => ({ horizon: i })),
}
let resource = { data, items: data.items, total: 1, page: 1, pageSize: 20, setPage: () => {} }
let filters
let enabled
let researchEnabled
let cursor = 0
let dirty = false
const slots = []
const context = vm.createContext({
  adminService: { getExperimentStatistics() {} },
  researchStatisticsService: { getCohort() {} },
  filterResearchStatistics: (cohort) => cohort,
  useMemo: (fn) => fn(),
  useAdminPage: (_, params, active) => { enabled = active; filters = JSON.parse(JSON.stringify(params)); return resource },
  useAdminResource: (_, params, active) => { researchEnabled = active; return { data: null, loading: true } },
  useState: (initial) => {
    const index = cursor++
    if (!(index in slots)) slots[index] = initial
    return [slots[index], (value) => {
      const next = typeof value === 'function' ? value(slots[index]) : value
      if (next !== slots[index]) { slots[index] = next; dirty = true }
    }]
  },
})
vm.runInContext(source, context)
function render() {
  let view
  for (let i = 0; i < 5; i++) {
    cursor = 0; dirty = false
    view = context.useAdminExperimentStatistics()
    if (!dirty) return view
  }
  throw new Error('Statistics hook did not settle')
}

let view = render()
assert.equal(view.source, 'research')
assert.equal(researchEnabled, true)
assert.equal(enabled, false) // best-Test endpoint disabled by default
assert.equal(view.data, null) // never relabel the old exploratory results as research
view.changeSource('exploratory')
view = render()
assert.equal(enabled, true)
assert.equal(researchEnabled, false)
assert.deepEqual(filters, {})
assert.equal(view.groups.length, 2)
view.updateFilter('group_id', 'b1')
view = render()
assert.equal(view.experiments.length, 1)
view.updateFilter('experiment_id', 'e1')
view.updateFilter('session_id', 's1')
view.updateFilter('horizon', '3')
view = render()
assert.deepEqual(filters, { group_id: 'b1', experiment_id: 'e1', horizon: '3' })

// Always aggregate all Test sessions; changing batch clears the old experiment.
view.updateFilter('group_id', 'b2')
view = render()
assert.deepEqual(filters, { group_id: 'b2', horizon: '3' })
assert.equal(view.experiments[0].experiment_id, 'e2')
view.updateFilter('horizon', '')
view = render()
assert.ok(!('horizon' in filters))

// Do not carry over another source/filter's data when its request is in flight.
resource = { ...resource, data: null, items: [], loading: true }
view = render()
assert.equal(view.data, null)
view.reset()
render()
assert.deepEqual(filters, {})
view.changeSource('research')
view = render()
assert.equal(view.source, 'research')
assert.equal(view.data, null)
console.log('Admin statistics batch filters, all Test sessions and refresh layout passed')
