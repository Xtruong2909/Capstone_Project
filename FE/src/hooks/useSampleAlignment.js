import { useEffect, useState } from 'react'
import { requestSampleAlignment } from '../services/featureEdaService'

export function useSampleAlignment(datasetId, fileId, jobId, targetId) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(Boolean(targetId))
  const [error, setError] = useState('')

  function message(failure) {
    const detail = failure.response?.data?.detail
    return typeof detail === 'string' ? detail : 'Không thể đọc hoặc đồng bộ bộ dữ liệu đã lưu.'
  }

  useEffect(() => {
    if (!targetId) return
    const request = new AbortController()
    requestSampleAlignment(datasetId, fileId, jobId, targetId, null, request.signal)
      .then(setData).catch(failure => { if (!request.signal.aborted) setError(message(failure)) })
      .finally(() => { if (!request.signal.aborted) setBusy(false) })
    return () => request.abort()
  }, [datasetId, fileId, jobId, targetId])

  async function run(action) {
    setBusy(true)
    setError('')
    try {
      setData(await requestSampleAlignment(datasetId, fileId, jobId, targetId, action))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return { data, busy, error, run }
}
