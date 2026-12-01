import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

const source = fs.readFileSync(new URL('../src/hooks/useAdminForecastOrigins.js', import.meta.url), 'utf8')
  .replace(/^import .*\r?\n/gm, '').replace('export function', 'function')
const list = () => {}
const get = () => {}
let catalog = { data: [
  { group_id: 'b1', group_name: 'Batch 01', experiment_id: 'new' },
  { group_id: 'b1', group_name: 'Batch 01', experiment_id: 'old' },
  { group_id: 'b2', group_name: 'Batch 02', experiment_id: 'other' },
], reload() {} }
let params
let enabled
const slots = []
let cursor = 0
const context = vm.createContext({
  adminService: { getForecastOriginExperiments: list, getForecastOrigins: get },
  useMemo: fn => fn(),
  useState: initial => {
    const i = cursor++
    if (!(i in slots)) slots[i] = initial
    return [slots[i], value => { slots[i] = value }]
  },
  useAdminResource: (load, query, active) => {
    if (load === list) return catalog
    params = JSON.parse(JSON.stringify(query)); enabled = active
    return { data: { selected_session_id: 's1' }, reload() {} }
  },
})
vm.runInContext(source, context)
const render = () => { cursor = 0; return context.useAdminForecastOrigins() }
let state = render()
assert.equal(state.experimentId, 'new')
assert.equal(enabled, true)
state.selectOrigin('2018-11-01T06:05:00Z'); state = render()
assert.equal(params.session_id, 's1')
assert.equal(params.origin_time, '2018-11-01T06:05:00Z')
state.selectSession('s2'); state = render()
assert.equal(params.session_id, 's2')
assert.ok(!params.origin_time)
state.selectExperiment('old'); state = render()
assert.deepEqual(params, { group_id: 'b1', experiment_id: 'old' })
state.selectGroup('b2'); state = render()
assert.deepEqual(params, { group_id: 'b2', experiment_id: 'other' })
state.selectSession('other-session'); render()
// A catalog refresh that removes the selected batch cannot leak its session.
catalog = { ...catalog, data: catalog.data.filter(row => row.group_id === 'b1') }
state = render()
assert.deepEqual(params, { group_id: 'b1', experiment_id: 'new' })
catalog = { ...catalog, data: [] }; render()
assert.equal(enabled, false)
console.log('Admin origin selectors default to newest run and reset dependent selections')
