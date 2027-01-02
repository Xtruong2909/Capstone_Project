import { useEffect, useMemo, useRef, useState } from 'react'
import { requestTrafficTestPrediction } from '../services/featureEdaService'

const message = failure => {
  const detail = failure.response?.data?.detail
  return typeof detail === 'string' ? detail : 'Không thể đọc hoặc chạy dự báo Test.'
}

export function useTrafficTestPrediction(datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId) {
  const input = useMemo(() => ({ datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId }),
    [datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId])
  const ready = Boolean(targetId && splitId && configId && runId && finalId)
  const [source, setSource] = useState(null)
  const [choice, setChoice] = useState('')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(ready)
  const [error, setError] = useState('')
  const [batch, setBatch] = useState(null)
  const controller = useRef(null)

  useEffect(() => {
    if (!ready) return
    const request = new AbortController()
    controller.current = request
    requestTrafficTestPrediction(input, { signal: request.signal })
      .then(data => { if (!request.signal.aborted) setSource(data) })
      .catch(failure => { if (!request.signal.aborted) setError(message(failure)) })
      .finally(() => { if (!request.signal.aborted) setBusy(false) })
    return () => request.abort()
  }, [input, ready])

  function markSaved(id) {
    setSource(previous => ({ ...previous, choices: previous.choices.map(row =>
      row.id === id ? { ...row, saved: true } : row) }))
  }

  async function execute(run) {
    const signal = controller.current.signal
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const data = await requestTrafficTestPrediction(input, { choice, run, signal })
      if (signal.aborted) return
      setResult(data)
      if (data.rows) markSaved(choice)
    } catch (failure) {
      if (!signal.aborted) setError(message(failure))
    } finally {
      if (!signal.aborted) setBusy(false)
    }
  }

  async function executeAll() {
    const pending = source.choices.filter(row => !row.saved)
    if (busy || !pending.length) return
    const signal = controller.current.signal
    let completed = 0
    const failures = []
    setBusy(true)
    setError('')
    try {
      for (const row of pending) {
        if (signal.aborted) return
        setBatch({ current: row, completed, total: pending.length, failures: [...failures] })
        try {
          const data = await requestTrafficTestPrediction(input, { choice: row.id, run: true, signal })
          if (signal.aborted) return
          markSaved(row.id)
          if (row.id === choice) setResult(data)
          completed++
        } catch (failure) {
          if (signal.aborted) return
          failures.push({ row, message: message(failure) })
        }
      }
      setBatch({ current: null, completed, total: pending.length, failures })
    } finally {
      if (!signal.aborted) setBusy(false)
    }
  }
  return { source, choice, result, busy, error, ready, batch, execute, executeAll, choose: value => {
    setChoice(value)
    setResult(null)
    setError('')
  } }
}
