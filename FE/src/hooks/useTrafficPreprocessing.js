import { useEffect, useState } from 'react'
import { requestTrafficPreprocessing } from '../services/featureEdaService'

const message = failure => {
  const detail = failure.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Không thể kiểm tra hoặc tiền xử lý dữ liệu.'
}

export function useTrafficPreprocessing(datasetId, fileId, jobId, targetId, splitId) {
  const [source, setSource] = useState(null)
  const [method, setMethod] = useState('none')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(Boolean(targetId && splitId))
  const [error, setError] = useState('')

  useEffect(() => {
    if (!targetId || !splitId) return
    const request = new AbortController()
    requestTrafficPreprocessing(datasetId, fileId, jobId, targetId, splitId, null, null, request.signal)
      .then(setSource).catch(failure => { if (!request.signal.aborted) setError(message(failure)) })
      .finally(() => { if (!request.signal.aborted) setBusy(false) })
    return () => request.abort()
  }, [datasetId, fileId, jobId, targetId, splitId])

  async function run(action) {
    setBusy(true)
    setError('')
    try {
      setResult(await requestTrafficPreprocessing(datasetId, fileId, jobId, targetId, splitId, action, method))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return { source, result, busy, error, method, run, changeMethod: value => {
    setMethod(value)
    setResult(null)
    setError('')
  } }
}
