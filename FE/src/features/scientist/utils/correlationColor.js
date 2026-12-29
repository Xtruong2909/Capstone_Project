export function correlationColor(value) {
  if (value == null) return '#e5e7eb'
  return value < 0 ? `rgba(37, 99, 235, ${Math.abs(value) * 0.55})` : `rgba(220, 38, 38, ${value * 0.55})`
}

export function informationColor(value, maximum) {
  if (value == null) return correlationColor(null)
  return `rgba(21, 91, 188, ${maximum > 0 ? 0.65 * value / maximum : 0})`
}

export function formatRankChange(before, after, text) {
  if (before == null || after == null) return 'N/A'
  const change = before - after
  if (change > 0) return `${text('Up', 'Tăng')} ${change}`
  if (change < 0) return `${text('Down', 'Giảm')} ${-change}`
  return text('Unchanged', 'Không đổi')
}
