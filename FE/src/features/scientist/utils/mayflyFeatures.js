import { localTimestamp } from './mayflyTemporalAggregation.js'

export function featureAsset(filename) {
  return `${import.meta.env.BASE_URL}mayfly-spatiotemporal-features/${filename}`
}

export async function readFeatureArtifact(filename, signal) {
  const response = await fetch(featureAsset(filename), { signal, cache: 'no-cache' })
  if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('Không tải được kết quả xây dựng đặc trưng.')
  }
  return response.json()
}

export function getLagRows({ day, origin, configuration, stride, current, previous }) {
  const width = configuration.resolution_seconds
  const observations = width / stride
  const rows = []
  for (let lag = 1; lag <= configuration.input_steps; lag++) {
    const end = origin - (lag - 1) * width
    const source = end <= 0 ? previous : current
    if (!source) return null
    const index = source.seconds_from_midnight.indexOf(end <= 0 ? end + 86400 : end)
    const bin = source.resolutions[configuration.resolution]?.[index]
    if (!bin || bin[2] !== observations || !bin.slice(0, 2).every(Number.isFinite)) return null
    rows.push([
      `Lag ${lag}`, localTimestamp(day, end - width), localTimestamp(day, end), bin[0], bin[1],
    ])
  }
  return rows
}
