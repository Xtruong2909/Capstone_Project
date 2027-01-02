import { useEffect, useMemo, useState } from 'react'
import { requestTrafficFinalTraining } from '../services/featureEdaService'

const message = failure => {
  const detail = failure.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Không thể xử lý huấn luyện cuối.'
}

export function useTrafficFinalTraining(datasetId, fileId, jobId, targetId, splitId, method, configId, runId) {
  const input = useMemo(() => ({ datasetId, fileId, jobId, targetId, splitId, method, configId, runId }),
    [datasetId, fileId, jobId, targetId, splitId, method, configId, runId])
  const [report, setReport] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    if (!configId || !runId || !targetId || !splitId) return
    const request = new AbortController()
    let timer
    async function load() {
      try {
        const result = await requestTrafficFinalTraining(input, { signal: request.signal })
        if (request.signal.aborted) return
        setReport(result)
        if (result.status === 'running') timer = setTimeout(load, 1000)
      } catch (failure) {
        if (!request.signal.aborted) setError(message(failure))
      }
    }
    load()
    return () => { request.abort(); clearTimeout(timer) }
  }, [input, targetId, splitId, configId, runId, refresh])

  async function run(operation, groups) {
    setBusy(true)
    setError('')
    try {
      const result = await requestTrafficFinalTraining(input, { operation, groups })
      setReport(result)
      setRefresh(value => value + 1)
      return true
    } catch (failure) {
      setError(message(failure))
      return false
    } finally {
      setBusy(false)
    }
  }

  return { report, busy, error, run }
}
