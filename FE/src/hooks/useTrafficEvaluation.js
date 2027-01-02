import { useEffect, useMemo, useState } from 'react'
import { requestTrafficEvaluation } from '../services/featureEdaService'

const message = failure => {
  const detail = failure.response?.data?.detail
  return typeof detail === 'string' ? detail : 'Không thể đọc hoặc đánh giá kết quả dự báo.'
}

export function useTrafficEvaluation(datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId) {
  const input = useMemo(() => ({ datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId }),
    [datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId])
  const ready = Boolean(targetId && splitId && configId && runId && finalId)
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(ready)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!ready) return
    const request = new AbortController()
    requestTrafficEvaluation(input, { signal: request.signal })
      .then(value => { if (!request.signal.aborted) setData(value) })
      .catch(failure => { if (!request.signal.aborted) setError(message(failure)) })
      .finally(() => { if (!request.signal.aborted) setBusy(false) })
    return () => request.abort()
  }, [input, ready])

  async function run(action) {
    setBusy(true)
    setError('')
    try {
      setData(await requestTrafficEvaluation(input, { action }))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }
  return { data, busy, error, ready, run }
}
