import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('quality report distinguishes rows, cells and interpolation and hides unconfigured flags', async () => {
  const vite = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
  try {
    const { QualityResults } = await vite.ssrLoadModule('/src/features/scientist/pages/ScientistQualityPanel.jsx')
    const file = { id: 'a', filename: 'part_1.csv', rows: 4, duplicates: 1, issues: {}, examples: {},
      columns: [{ name: 'velocity_x', valid: 2, missing: 1, invalid: 1 }], time: null, interpolation: null }
    const result = { files: [file], rows: 4, missing_rows: 1, duplicates: 1, columns: file.columns,
      issues: {}, multiplier: 1.5, interpolation: null }
    const render = (data) => renderToStaticMarkup(createElement(QualityResults, {
      result: data, text: (en, vi) => vi, number: (value) => value == null ? '—' : String(value),
    }))
    const html = render(result)
    assert.match(html, /Bản ghi có ô thiếu/)
    assert.match(html, /Ô bị thiếu/)
    assert.match(html, /25%/)
    assert.match(html, /Cách tính và nguồn tham khảo/)
    assert.match(html, /p = \(1 \/ 4\) × 100% ≈ 25%/)
    assert.doesNotMatch(html, /<h4>Dữ liệu nội suy<\/h4>/)
    assert.match(render({ ...result, interpolation: { valid: 2, count: 1, unknown: 2 } }), /50%/)
    const flags = render({ ...result, interpolation: { valid: 2, count: 1, unknown: 1, missing: 1, invalid: 0 } })
    assert.match(flags, /Trạng thái nội suy chưa xác định \(2\)/)
    assert.match(flags, /Ý nghĩa mã 2 cần được xác minh từ tác giả hoặc metadata/)
  } finally {
    await vite.close()
  }
})
