import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('relationship matrix mirrors pairs and does not display undefined correlations as zero', async () => {
  const vite = await createServer({ server: { middlewareMode: true, ws: false }, appType: 'custom' })
  try {
    const { MatrixResults } = await vite.ssrLoadModule('/src/features/scientist/pages/ScientistRelationshipPanel.jsx')
    const columns = [{ name: 'speed' }, { name: 'distance' }]
    const result = { columns, pairs: [
      { x: 'speed', y: 'speed', pearson: 1, spearman: 1, valid: 3, excluded: 1 },
      { x: 'speed', y: 'distance', pearson: null, spearman: null, valid: 2, excluded: 2 },
      { x: 'distance', y: 'distance', pearson: null, spearman: null, valid: 2, excluded: 2 },
    ] }
    const html = renderToStaticMarkup(createElement(MatrixResults, { result, onPair() {},
      text: (_, vi) => vi, number: String, format: (value) => value == null ? '—' : String(value) }))
    assert.match(html, /speed × distance: —/)
    assert.match(html, /distance × speed: —/)
    assert.match(html, /speed × speed: 1/)
    assert.match(html, /Bảng tổng hợp cặp biến/)
  } finally {
    await vite.close()
  }
})
