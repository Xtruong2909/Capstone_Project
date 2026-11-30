import { test } from 'node:test'
import assert from 'node:assert/strict'
import { compareFlowAudit, validAuditCount } from '../src/services/trafficFlowAuditMath.js'

const audit = { minute: { a_to_b: 2, b_to_a: 3, crossings: 5, traffic_flow: 5, complete: true }, reference_matches: true }
const review = { forward: '2', reverse: '3', coverageChecked: true, independentlyCounted: true, reviewer: 'Test fixture', reference: 'Synthetic fixture only' }

test('no manual input cannot become a match or be treated as zero', () => {
  assert.equal(compareFlowAudit(audit, null), null)
  for (const value of ['', ' ', -1, 1.5, NaN, Infinity, true]) assert.equal(validAuditCount(value), false)
})
test('equal totals with wrong directions are still a discrepancy', () => {
  const comparison = compareFlowAudit(audit, { ...review, forward: '3', reverse: '2' })
  assert.equal(comparison.absoluteDifference, 0)
  assert.equal(comparison.verdict, 'discrepancy')
})
test('matching counts require observed minute, coverage and independent human entry', () => {
  assert.equal(compareFlowAudit(audit, review).verdict, 'counts_match')
  assert.equal(compareFlowAudit(audit, { ...review, coverageChecked: false }).verdict, 'ineligible')
  assert.equal(compareFlowAudit(audit, { ...review, independentlyCounted: false }).verdict, 'ineligible')
  assert.equal(compareFlowAudit({ ...audit, reference_matches: false }, review).verdict, 'ineligible')
  assert.equal(compareFlowAudit({ ...audit, minute: { ...audit.minute, traffic_flow: null } }, review).verdict, 'ineligible')
})
test('zero manual count never divides by zero or invents percentage accuracy', () => {
  const comparison = compareFlowAudit(audit, { ...review, forward: '0', reverse: '0' })
  assert.equal(comparison.relativeDifference, null)
  assert.equal(comparison.absoluteDifference, 5)
  assert.equal(comparison.verdict, 'discrepancy')
})
