import { useEffect, useState } from 'react'
import { requestExpandingSplit } from '../services/featureEdaService'

const DEFAULTS = { initial_train_days: '1', validation_days: '1', test_days: '1', expansion_step: '1' }
const message = failure => {
  const detail = failure.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Không thể xử lý bộ dữ liệu đã đồng bộ.'
}

export function useTrafficExpandingSplit(datasetId, fileId, jobId, targetId) {
  const [source, setSource] = useState(null)
  const [report, setReport] = useState(null)
  const [settings, setSettings] = useState(DEFAULTS)
  const [busy, setBusy] = useState(Boolean(targetId))
  const [error, setError] = useState('')
  const values = Object.fromEntries(Object.entries(settings).map(([key, value]) => [key, Number(value)]))
  const valid = Object.values(values).every(value => Number.isSafeInteger(value) && value > 0)

  useEffect(() => {
    if (!targetId) return
    const request = new AbortController()
    requestExpandingSplit(datasetId, fileId, jobId, targetId, null, null, request.signal)
      .then(setSource).catch(failure => { if (!request.signal.aborted) setError(message(failure)) })
      .finally(() => { if (!request.signal.aborted) setBusy(false) })
    return () => request.abort()
  }, [datasetId, fileId, jobId, targetId])

  function change(key, value) {
    setSettings(previous => ({ ...previous, [key]: value }))
    setReport(null)
    setError('')
  }

  async function run(action) {
    setBusy(true)
    setError('')
    try {
      setReport(await requestExpandingSplit(datasetId, fileId, jobId, targetId, action, values))
    } catch (failure) {
      setReport(null)
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return { source, report, settings, valid, busy, error, change, run }
}
