export function temporalAggregationAsset(filename) {
  return `${import.meta.env.BASE_URL}mayfly-temporal-aggregation/${filename}`
}

export async function readTemporalAggregation(filename, signal) {
  const response = await fetch(temporalAggregationAsset(filename), { signal, cache: 'no-cache' })
  if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('Không tải được kết quả tổng hợp cho lựa chọn này.')
  }
  return response.json()
}

export function clockTime(seconds) {
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((part) => String(part).padStart(2, '0')).join(':')
}

export function secondsFromClock(value, fallback) {
  if (!value) return fallback
  const [hours, minutes, seconds = 0] = value.split(':').map(Number)
  return hours * 3600 + minutes * 60 + seconds
}

export function localTimestamp(day, seconds) {
  // UTC arithmetic here only shifts calendar fields; stored timestamps have no UTC offset.
  const date = new Date(Date.parse(day + 'T00:00:00Z') + seconds * 1000)
  return date.toISOString().slice(0, 19).replace('T', ' ')
}
