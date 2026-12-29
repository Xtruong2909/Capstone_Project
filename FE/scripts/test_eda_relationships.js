import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('relationship matrix mirrors pairs and does not display undefined correlations as zero', async () => {
  const vite = await createServer({ server: { middlewareMode: true, ws: false }, appType: 'custom' })
  try {
    const { default: Panel, MatrixResults, RelationshipControls, relationshipVariables } =
      await vite.ssrLoadModule('/src/features/scientist/pages/ScientistRelationshipPanel.jsx')
    const automatic = renderToStaticMarkup(createElement(Panel, {
      datasetId: 'dataset', fileId: 'file', visible: true, text: (_, vi) => vi, number: String,
      source: { profile: 'pneuma', sessions: [{ session_id: 'recording', filename: 'recording.csv' }] },
    }))
    assert.match(automatic, /value="auto" selected=""/)
    assert.match(automatic, /Bắt đầu phân tích tự động/)
    assert.match(automatic, /Xem kết quả đã lưu/)
    assert.doesNotMatch(automatic, /Các biến đưa vào ma trận|Đảo X và Y/)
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
    const vehicleResult = {
      columns: ['avg_speed', 'traveled_d'].map((name) => ({ name, observation_unit: 'vehicle' })),
      pairs: result.pairs.map((pair) => ({
        ...pair,
        x: pair.x === 'speed' ? 'avg_speed' : 'traveled_d',
        y: pair.y === 'speed' ? 'avg_speed' : 'traveled_d',
      })),
    }
    const vehicleHtml = renderToStaticMarkup(createElement(MatrixResults, { result: vehicleResult, onPair() {},
      text: (_, vi) => vi, number: String, format: (value) => value == null ? '—' : String(value) }))
    assert.match(vehicleHtml, /Ma trận tương quan · Theo phương tiện/)
    assert.match(vehicleHtml, /avg_speed × traveled_d: — · 2 cặp hợp lệ/)
    assert.match(vehicleHtml, /traveled_d × avg_speed: — · 2 cặp hợp lệ/)
    assert.match(vehicleHtml, /disabled="" aria-label="avg_speed × avg_speed: 1 · 3 cặp hợp lệ"/)

    const legacyMetadata = ['AVG_SPEED', 'traveled_d', 'speed', 'lon_acc', 'lat_acc', 'lat', 'type']
      .map((name) => ({ name }))
    for (const [level, expected] of [
      ['vehicle', ['traveled_d', 'avg_speed']],
      ['observation', ['speed', 'lon_acc', 'lat_acc']],
    ]) {
      const variables = relationshipVariables(legacyMetadata, level)
      assert.deepEqual(variables.map(({ name }) => name), expected)
      const controls = renderToStaticMarkup(createElement(RelationshipControls, {
        datasetId: 'dataset', fileId: 'file', variables, pneuma: true, text: (_, vi) => vi, number: String,
      }))
      assert.equal((controls.match(/<select>/g) ?? []).length, 2)
      assert.equal((controls.match(/selected=""/g) ?? []).length, 2)
      assert.match(controls, /Phân tích mối quan hệ/)
      assert.doesNotMatch(controls, /ma trận|type="checkbox"/i)
      assert.doesNotMatch(controls, /Cần ít nhất hai biến định lượng/)
    }
    const genericControls = renderToStaticMarkup(createElement(RelationshipControls, {
      datasetId: 'dataset', fileId: 'file', variables: columns, text: (_, vi) => vi, number: String,
    }))
    assert.match(genericControls, /Phân tích mối quan hệ/)
    assert.doesNotMatch(genericControls, /ma trận|type="checkbox"/i)
  } finally {
    await vite.close()
  }
})
