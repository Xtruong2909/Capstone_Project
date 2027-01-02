import { useEffect, useMemo, useState } from 'react'
import { requestTrafficTuning } from '../services/featureEdaService'

const message = failure => {
  const detail = failure.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Không thể xử lý lượt hiệu chỉnh.'
}

export function useTrafficTuning(datasetId, fileId, jobId, targetId, splitId, method, configId, runId, group) {
  const input = useMemo(() => ({ datasetId, fileId, jobId, targetId, splitId, method, configId }),
    [datasetId, fileId, jobId, targetId, splitId, method, configId])
  const [source, setSource] = useState(null)
  const [report, setReport] = useState(null)
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    if (!targetId || !splitId || !configId) return
    const request = new AbortController()
    requestTrafficTuning(input, { signal: request.signal })
      .then(data => { if (!request.signal.aborted) setSource(data) })
      .catch(failure => { if (!request.signal.aborted) setError(message(failure)) })
    return () => request.abort()
  }, [input, targetId, splitId, configId, refresh])

  useEffect(() => {
    if (!runId && !group || !configId) return
    const request = new AbortController()
    let timer
    async function load() {
      try {
        const data = await requestTrafficTuning(input, { runId, group, signal: request.signal })
        if (request.signal.aborted) return
        if (runId) setReport(data)
        else setPreview({ group, rows: data.details })
        if (data.status === 'running' || data.status === 'pending') timer = setTimeout(load, 1000)
      } catch (failure) {
        if (!request.signal.aborted) setError(message(failure))
      }
    }
    load()
    return () => { request.abort(); clearTimeout(timer) }
  }, [input, runId, group, configId, refresh])

  async function run(operation, groups) {
    setBusy(true)
    setError('')
    try {
      const data = await requestTrafficTuning(input, { runId, operation, groups })
      setRefresh(value => value + 1)
      return data
    } catch (failure) {
      setError(message(failure))
      return null
    } finally {
      setBusy(false)
    }
  }
  return { source, report: report?.id === runId ? report : null,
    preview: preview?.group === group ? preview.rows : null, busy, error, run }
}
