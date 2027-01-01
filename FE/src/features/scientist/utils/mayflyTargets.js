import { localTimestamp, secondsFromClock } from './mayflyTemporalAggregation.js'

export function targetAsset(filename) {
  return `${import.meta.env.BASE_URL}mayfly-target-construction/${filename}`
}

export async function readTargetArtifact(filename, signal) {
  const response = await fetch(targetAsset(filename), { signal, cache: 'no-cache' })
  if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('Không tải được dữ liệu Target.')
  }
  return response.json()
}

export function targetTableRows({ series, day, from, to, result, horizonSeconds }) {
  const start = secondsFromClock(from, 0)
  const stop = secondsFromClock(to, 86399)
  return series.seconds.flatMap((seconds, index) => {
    if (seconds < start || seconds > stop || !(series.configuration_mask[index] & result.configuration_mask)) {
      return []
    }
    const origin = localTimestamp(day, seconds)
    return [[origin, origin, localTimestamp(day, seconds + horizonSeconds), series.volume[index]]]
  })
}
