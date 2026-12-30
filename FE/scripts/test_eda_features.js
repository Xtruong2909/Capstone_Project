import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('step 6 puts batch calculation behind measurement confirmation and shows a results section', async () => {
  const vite = await createServer({ server: { middlewareMode: true, ws: false }, appType: 'custom' })
  try {
    const { default: Panel, featureRecordingStart, featureInstant } = await vite.ssrLoadModule('/src/features/scientist/pages/ScientistFeaturePanel.jsx')
    const start = featureRecordingStart('continuous_timelines', { filename: 'Intersection_1_pool-d1_15_54_47_16_1.csv' })
    const ingolstadt = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Berlin', timeStyle: 'medium' })
    assert.equal(ingolstadt.format(featureInstant('0 s', start)), '15:54:47')
    assert.equal(ingolstadt.format(featureInstant('60 s', start)), '15:55:47')
    assert.equal(featureRecordingStart('continuous_timelines', { filename: 'Intersection_3_pool-d3_17_03_19_17_3.csv' }),
      '2023-07-06T17:03:19+02:00')
    assert.equal(featureInstant('60 s', featureRecordingStart('continuous_timelines', { filename: 'unknown.csv' })), null)
    const html = renderToStaticMarkup(createElement(Panel, {
      datasetId: 'd', fileId: 'f', source: { profile: 'tumdot', sessions: [{ session_id: 's', filename: 'session.csv' }] },
      measurement: false, text: (en) => en, number: String,
    }))
    assert.match(html, /Open counting line workspace/)
    assert.match(html, /Results by recording/)
    assert.match(html, /Loading saved counting line/)
    assert.doesNotMatch(html, /No confirmed counting line/)
    assert.doesNotMatch(html, /6\.2|Calculate traffic features|Draw A|lag features/i)
    const measurement = renderToStaticMarkup(createElement(Panel, {
      datasetId: 'd', fileId: 'f', source: { profile: 'tumdot',
        sessions: [{ session_id: 's', filename: 'session.csv' }, { session_id: 't', filename: 'session-2.csv' }] },
      measurement: true, text: (en) => en, number: String,
    }))
    assert.match(measurement, /Confirm counting line and return/)
    assert.match(measurement, /Calculate all 2 recordings/)
    assert.match(measurement, /Confirm counting line and return · All recordings/)
    assert.doesNotMatch(measurement, /Confirm to enable calculation|All recordings cover this A–B location/)
    assert.doesNotMatch(measurement, /Advanced settings|Column mapping and units|Line name|Coordinate system/)
    const customMeasurement = renderToStaticMarkup(createElement(Panel, {
      datasetId: 'd', fileId: 'f', source: { profile: 'unknown', sessions: [{ session_id: 's', filename: 'session.csv' }] },
      measurement: true, text: (en) => en, number: String,
    }))
    assert.match(customMeasurement, /Coordinate system/)
    const { default: LineChart } = await vite.ssrLoadModule('/src/features/scientist/components/LineChart.jsx')
    const chart = renderToStaticMarkup(createElement(LineChart, {
      title: 'Flow', values: [1, null, 3], labels: ['07:02', '07:03', '07:12'],
      minutes: [2, 3, 12], minuteLabel: (minute) => `07:${String(minute).padStart(2, '0')}`,
    }))
    assert.match(chart, /07:07/)
    assert.match(chart, /fill="#edf2f7"/)
    assert.match(chart, /d="M46\.0,[\d.]+ M542\.0,[\d.]+"/)
    const { default: LagAnalysis } = await vite.ssrLoadModule('/src/features/scientist/components/LagPearsonAnalysis.jsx')
    const { featureEdaService } = await vite.ssrLoadModule('/src/services/featureEdaService.js')
    const analysis = renderToStaticMarkup(createElement(LagAnalysis, {
      api: featureEdaService('d', 'f'), jobId: 'job', text: (en) => en, number: String,
    }))
    assert.match(analysis, /aria-pressed="true">Pearson Correlation/)
    assert.match(analysis, /aria-pressed="false">RQ1 Summary/)
  } finally {
    await vite.close()
  }
})

test('feature workspaces reuse cached pages and view state only for the same file, version and login', async () => {
  const vite = await createServer({ server: { middlewareMode: true, ws: false }, appType: 'custom' })
  try {
    const { featureEdaService } = await vite.ssrLoadModule('/src/services/featureEdaService.js')
    const { authStorage } = await vite.ssrLoadModule('/src/services/authStorage.js')
    const workspace = featureEdaService('dataset', 'file', 'v1')
    workspace.memory('view', () => new Map()).set('result-session', 'selected')
    const returned = featureEdaService('dataset', 'file', 'v1')
    assert.equal(returned, workspace)
    assert.equal(returned.memory('view', () => new Map()).get('result-session'), 'selected')
    assert.notEqual(featureEdaService('dataset', 'other-file', 'v1'), workspace)
    assert.notEqual(featureEdaService('dataset', 'file', 'v2'), workspace)
    authStorage.save({ user: { id: 'scientist' }, csrf_token: 'test' })
    assert.notEqual(featureEdaService('dataset', 'file', 'v1'), workspace)
    authStorage.clear()
  } finally {
    await vite.close()
  }
})
