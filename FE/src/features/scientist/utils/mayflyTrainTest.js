import { localTimestamp } from './mayflyTemporalAggregation.js'

export function trainTestAsset(filename) {
  return `${import.meta.env.BASE_URL}mayfly-train-test/${filename}`
}

export async function readTrainTestArtifact(filename, signal) {
  const response = await fetch(trainTestAsset(filename), { signal, cache: 'no-cache' })
  if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('Không tải được dữ liệu Train/Test.')
  }
  return response.json()
}

function lagCoordinates(originSeconds, config, result) {
  const firstDay = config.train.start.slice(0, 10)
  return Array.from({ length: result.input_steps }, (_, lag) => {
    const end = originSeconds - lag * result.resolution_seconds
    // Aggregation archives store the end of a local day as that day's 24:00.
    const midnight = Math.floor((end - config.stride_seconds) / 86400) * 86400
    return { day: localTimestamp(firstDay, midnight).slice(0, 10), second: end - midnight }
  })
}

export async function readSplitPreview({ index, offset, limit, config, result, fetchSeries, signal }) {
  const origins = index.origins_seconds.slice(offset, offset + limit)
  const locations = origins.map((origin) => lagCoordinates(origin, config, result))
  const days = [...new Set(locations.flatMap((lags) => lags.map(({ day }) => day)))]
  const archives = new Map(await Promise.all(config.input_detectors.flatMap((detector) =>
    days.map(async (day) => {
      const raw = await fetchSeries(`series/${detector}/${day}.json`, signal)
      const values = raw.resolutions[result.resolution]
      return [
        `${detector}/${day}`,
        new Map(raw.seconds_from_midnight.map((second, i) => [second, values[i]])),
      ]
    }),
  )))
  const binsPerWindow = result.resolution_seconds / config.stride_seconds
  const firstDay = config.train.start.slice(0, 10)
  return origins.map((origin, indexInPage) => {
    const x = config.input_detectors.flatMap((detector) => {
      const pairs = locations[indexInPage].map(({ day, second }) => {
        const entry = archives.get(`${detector}/${day}`).get(second)
        if (!entry || entry[2] !== binsPerWindow || !entry.slice(0, 2).every(Number.isFinite)) {
          throw new Error('Không tìm thấy đặc trưng đã xác minh cho mốc dự báo này.')
        }
        return entry
      })
      // Same detector → variable → lag order as the existing X artifact.
      return [...pairs.map(([volume]) => volume), ...pairs.map(([, occupancy]) => occupancy)]
    })
    if (x.length !== config.feature_columns.length) {
      throw new Error('Số cột xem trước không khớp với tệp X.')
    }
    return [localTimestamp(firstDay, origin), ...x, index.target_volume[offset + indexInPage]]
  })
}
