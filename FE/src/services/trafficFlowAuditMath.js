export const validAuditCount = (value) => (typeof value === 'number' || typeof value === 'string' && value.trim() !== '')
  && Number.isSafeInteger(Number(value)) && Number(value) >= 0 && Number(value) <= 100000

export function compareFlowAudit(audit, review) {
  if (!audit || !review || !validAuditCount(review.forward) || !validAuditCount(review.reverse)) return null
  const manual = Number(review.forward) + Number(review.reverse)
  const automatic = audit.minute.crossings
  const eligible = audit.minute.complete && audit.minute.traffic_flow != null && audit.reference_matches
    && review.coverageChecked === true && review.independentlyCounted === true
    && Boolean(review.reviewer?.trim()) && Boolean(review.reference?.trim())
  const matches = Number(review.forward) === audit.minute.a_to_b && Number(review.reverse) === audit.minute.b_to_a
  return { manual, automatic, forwardDifference: audit.minute.a_to_b - Number(review.forward),
    reverseDifference: audit.minute.b_to_a - Number(review.reverse),
    absoluteDifference: Math.abs(automatic - manual),
    relativeDifference: manual ? Math.abs(automatic-manual)/manual*100 : null,
    verdict: !eligible ? 'ineligible' : matches ? 'counts_match' : 'discrepancy' }
}
