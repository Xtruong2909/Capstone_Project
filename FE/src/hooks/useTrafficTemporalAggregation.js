import { useEffect, useMemo, useRef, useState } from 'react'
import { featureEdaService } from '../services/featureEdaService'

function message(error) {
  const detail = error.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.[0]?.msg || error.message || 'Không thể tổng hợp thời gian.'
}

export function useTrafficTemporalAggregation(datasetId, fileId, jobId) {
  const api = useMemo(() => featureEdaService(datasetId, fileId), [datasetId, fileId])
  const active = useRef(null)
  const [source, setSource] = useState(null)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState('load')
  const [error, setError] = useState('')
  const [captureJob, setCaptureJob] = useState(null)
  useEffect(() => {
    const initial = new AbortController()
    active.current = initial
    api.temporalOverview(jobId, initial.signal).then(data => {
      if (!initial.signal.aborted) {
        setSource(data)
        setResult(data.saved?.summary.length === 3 ? data.saved : data.prepared ?? data.saved)
      }
    }).catch(failure => {
      if (!initial.signal.aborted) setError(message(failure))
    }).finally(() => { if (!initial.signal.aborted) setBusy('') })
    return () => initial.abort()
  }, [api, jobId])

  useEffect(() => {
    if (!captureJob || !['QUEUED', 'RUNNING'].includes(captureJob.status)) return
    const poll = new AbortController()
    const timer = setTimeout(async () => {
      try {
        setCaptureJob(await api.status(captureJob.id, poll.signal))
      } catch (failure) {
        if (!poll.signal.aborted) { setError(message(failure)); setCaptureJob(null) }
      }
    }, 1800)
    return () => { clearTimeout(timer); poll.abort() }
  }, [api, captureJob])

  async function execute(action, config = {}) {
    const controller = active.current
    setBusy(action)
    setError('')
    try {
      const data = await api.temporalAction(jobId, action, config, controller.signal)
      if (action === 'capture') setCaptureJob(data)
      if (action === 'run' || action === 'save') setResult(data)
      return data
    } catch (failure) {
      if (!controller.signal.aborted) setError(message(failure))
      return null
    } finally { if (!controller.signal.aborted) setBusy('') }
  }

  return { source, result, busy, error, captureJob, execute }
}
