import { useState } from 'react'
import { requestTrafficTarget } from '../services/featureEdaService'

export function useTrafficTarget(datasetId, fileId, jobId, count) {
  const [window, setWindow] = useState('60')
  const [horizons, setHorizons] = useState(['60', '180', '300'])
  const [report, setReport] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const width = Number(window)
  const offsets = horizons.map(Number)
  const valid = Number.isSafeInteger(width) && width > 0 && offsets.length > 0
    && offsets.every(h => Number.isSafeInteger(h) && h >= width) && new Set(offsets).size === offsets.length

  function edit(setValue, value) {
    setValue(value)
    setReport(null)
    setError('')
  }

  async function run(action) {
    setBusy(true)
    setError('')
    try {
      setReport(await requestTrafficTarget(datasetId, fileId, jobId, action, {
        input_steps: count, window: width, horizons: offsets,
      }))
    } catch (failure) {
      const detail = failure.response?.data?.detail
      const fallback = failure.response ? 'Máy chủ không thể xử lý Target.' : 'Không gửi được yêu cầu Target. Hãy tải lại trang và thử lại.'
      setError(typeof detail === 'string' ? detail : detail?.[0]?.msg || fallback)
    } finally {
      setBusy(false)
    }
  }

  return { window, horizons, report, busy, error, valid, run,
    changeWindow: value => edit(setWindow, value), changeHorizons: value => edit(setHorizons, value) }
}
