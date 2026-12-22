import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('outlier report distinguishes valid denominator and IQR zero', async () => {
  const vite = await createServer({ server: { middlewareMode: true, ws: false }, appType: 'custom' })
  try {
    const { default: Results } = await vite.ssrLoadModule('/src/features/scientist/pages/OutlierResults.jsx')
    const result = { method: 'iqr', threshold: 1.5, valid: 8, observations: 10, missing: 1, invalid: 1,
      lower: 0, upper: 0, above: 1, below: 1, column: { name: 'velocity_x', unit: 'm/s' },
      files: [{ id: 'a', filename: 'part_1.csv', valid: 8, above: 1, below: 1 }],
      histogram: [{ from: -1, to: 1, inside: 6, below: 1, above: 1 }],
      stats: { min: -1, max: 1, q1: 0, q3: 0, iqr: 0, median: 0, whisker_low: 0, whisker_high: 0 },
      points: [{ value: 1, side: 'above' }] }
    const html = renderToStaticMarkup(createElement(Results, { job: { result, scope: 'dataset' },
      text: (en, vi) => vi, number: (value) => value == null ? '—' : String(value) }))
    assert.match(html, /25%/)
    assert.match(html, /IQR = 0/)
    assert.match(html, /Ngưỡng chung toàn dataset/)
    assert.match(html, /1\/2 quan sát ngoại lệ hiển thị/)
  } finally {
    await vite.close()
  }
})
