import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let vite
let Results
before(async () => {
  vite = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
  Results = (await vite.ssrLoadModule('/src/features/scientist/pages/UnivariateResults.jsx')).default
})
after(async () => { await vite?.close() })

function render(result) {
  return renderToStaticMarkup(createElement(Results, {
    result: { mode: 'records', time_series: [], column: { name: 'category' }, ...result },
    text: (en, vi) => vi, number: (value) => value == null ? '—' : String(value),
  }))
}

test('categorical output shows record percentage without quantitative measures', () => {
  const markup = render({
    kind: 'category', series: [{ label: 'part_2.csv', count: 4,
      groups: [{ value: '1', count: 3, percent: 75, tracks: 2 }] }],
  })
  assert.match(markup, /75%/)
  assert.match(markup, /Tỷ lệ bản ghi/)
  assert.doesNotMatch(markup, /Trung bình|Histogram|Biến động theo thời gian/)
})

test('numeric comparison has charts and the empty result has no charts', () => {
  const populated = { kind: 'numeric', column: { name: 'speed', unit: 'm/s' }, series: [
    { label: 'Dataset A', count: 4, min: 1, max: 4, mean: 2.5, q1: 1.75, median: 2.5, q3: 3.25,
      std: 1.12, iqr: 1.5, skewness: 0, whisker_low: 1, whisker_high: 4, outside_values: [], outside_fences: 0 },
  ] }
  const markup = render(populated)
  assert.match(markup, /Histogram dùng chung khoảng chia/)
  assert.match(markup, /Biểu đồ hộp/)
  assert.match(markup, /50% giá trị ở giữa/)
  assert.doesNotMatch(render({ ...populated, series: [{ label: 'Empty', count: 0 }] }), /Histogram|Biểu đồ hộp/)
})
