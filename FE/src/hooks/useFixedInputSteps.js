import { useEffect, useMemo, useRef, useState } from 'react'
import { featureEdaService } from '../services/featureEdaService'

function message(error) {
  const detail = error.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Không thể đọc kết quả đặc trưng.'
}

export function useFixedInputSteps(datasetId, fileId, jobId) {
  const api = useMemo(() => featureEdaService(datasetId, fileId), [datasetId, fileId])
  const controller = useRef(null)
  const [source, setSource] = useState(null)
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('load')
  useEffect(() => {
    const request = new AbortController()
    controller.current = request
    api.fixedInputStepsSource(jobId, request.signal).then(data => {
      if (!request.signal.aborted) setSource(data)
    }).catch(failure => {
      if (!request.signal.aborted) setError(message(failure))
    }).finally(() => { if (!request.signal.aborted) setBusy('') })
    return () => request.abort()
  }, [api, jobId])

  async function execute(action, steps) {
    const { signal } = controller.current
    setBusy(action)
    setError('')
    try {
      const data = await api.fixedInputSteps(jobId, action, steps, signal)
      if (signal.aborted) return
      setReport(data)
      if (action === 'save') setSource(current => ({
        ...current, saved_steps: [...new Set([...current.saved_steps, steps])].sort((a, b) => a - b),
      }))
    } catch (failure) {
      if (!signal.aborted) setError(message(failure))
    } finally {
      if (!signal.aborted) setBusy('')
    }
  }

  return { source, report, error, busy, execute, clear: () => { setReport(null); setError('') } }
}
