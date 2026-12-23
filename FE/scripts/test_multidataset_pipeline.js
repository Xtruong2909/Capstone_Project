import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'

import {
  formatAthensRecordingDateTime,
  formatDatasetDateTime,
  formatDatasetTime,
  formatTimezoneLabel,
  resolveSafeTimeZone,
} from '../src/features/scientist/utils/formatters.js'

const helpersSource = fs.readFileSync(
  new URL('../src/features/engineer/utils/engineerHelpers.js', import.meta.url),
  'utf8',
)
  .replace(/^import[\s\S]*?from ['"][^'"]+['"]\r?\n/gm, '')
  .replace(/export\s+(const|function)\s+/g, '$1 ')
const helpersCtx = vm.createContext({
  readEngineerStorage: (_k, fallback) => fallback,
  writeEngineerStorage: () => {},
})
vm.runInContext(
  `${helpersSource}\nglobalThis.ALLOWED_EXTENSIONS = ALLOWED_EXTENSIONS;\nglobalThis.formatStructureLabel = formatStructureLabel;`,
  helpersCtx,
)
const { ALLOWED_EXTENSIONS, formatStructureLabel } = helpersCtx

test('resolveSafeTimeZone falls back to UTC for invalid timezones', () => {
  assert.equal(resolveSafeTimeZone('Asia/Ho_Chi_Minh'), 'Asia/Ho_Chi_Minh')
  assert.equal(resolveSafeTimeZone('Europe/Berlin'), 'Europe/Berlin')
  assert.equal(resolveSafeTimeZone('Invalid/Zone'), 'UTC')
  assert.equal(resolveSafeTimeZone(''), 'UTC')
})

test('formatTimezoneLabel formats readable short labels across regions', () => {
  assert.equal(formatTimezoneLabel('Europe/Athens'), 'Athens')
  assert.equal(formatTimezoneLabel('Europe/Berlin'), 'Berlin')
  assert.equal(formatTimezoneLabel('Asia/Ho_Chi_Minh'), 'Ho Chi Minh')
  assert.equal(formatTimezoneLabel('UTC'), 'UTC')
})

test('formatDatasetDateTime and formatDatasetTime format across multiple timezones', () => {
  const instant = '2026-05-01T01:30:45Z'
  assert.equal(formatDatasetDateTime(instant, 'Asia/Ho_Chi_Minh'), '01/05/2026, 08:30')
  assert.equal(formatDatasetDateTime(instant, 'Europe/Berlin'), '01/05/2026, 03:30')
  assert.equal(formatDatasetDateTime(instant, 'UTC'), '01/05/2026, 01:30')
  assert.equal(formatDatasetTime(instant, 'Asia/Ho_Chi_Minh', { includeSeconds: true }), '08:30:45')
  assert.equal(formatDatasetTime(instant, 'Europe/Berlin', { includeSeconds: false }), '03:30')
})

test('formatAthensRecordingDateTime keeps exact backward compatibility', () => {
  assert.equal(formatAthensRecordingDateTime('2018-11-01T06:34:00Z'), '01/11/2018, 08:34')
  assert.equal(formatAthensRecordingDateTime('2018-10-24T06:34:00Z'), '24/10/2018, 09:34')
})

test('formatStructureLabel covers canonical multi-dataset formats', () => {
  assert.equal(formatStructureLabel('pneuma_trajectory'), 'Quỹ đạo UAV pNEUMA')
  assert.equal(formatStructureLabel('tidy_trajectory'), 'Quỹ đạo dạng bảng (Tidy Trajectory)')
  assert.equal(formatStructureLabel('tabular_parquet'), 'Apache Parquet (Canonical / Tabular)')
  assert.equal(formatStructureLabel('csv_with_header'), 'CSV tiêu chuẩn')
  assert.equal(formatStructureLabel('csv_without_header'), 'CSV không có header')
})

test('ALLOWED_EXTENSIONS supports CSV, TSV, and Parquet', () => {
  assert.ok(ALLOWED_EXTENSIONS.includes('.csv'))
  assert.ok(ALLOWED_EXTENSIONS.includes('.tsv'))
  assert.ok(ALLOWED_EXTENSIONS.includes('.parquet'))
})
