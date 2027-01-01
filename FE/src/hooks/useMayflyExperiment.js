import { useEffect, useMemo, useState } from 'react'
import { experimentError, mayflyExperimentService } from '../services/mayflyExperimentService'
import { getScientistSession } from '../services/scientistSession'

export const activeRun = run => ['queued', 'running', 'stopping'].includes(run?.status)

function initialReport(history, evaluationId) {
  return history.find(item => item.stage === 'evaluation' && item.status === 'completed' && item.id === evaluationId)
    ?? history.find(activeRun) ?? null
}

export function useMayflyExperiment(groupId, anchor, evaluationId) {
  const api = useMemo(() => mayflyExperimentService(groupId), [groupId])
  const cache = getScientistSession().mayfly
  const cacheKey = `evaluation:${groupId}:${anchor}`
  const [inputs, setInputs] = useState(() => cache.get(cacheKey) ?? null)
  const [current, setCurrent] = useState(() => initialReport(cache.get(cacheKey)?.history ?? [], evaluationId))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let disposed = false
    if (anchor) api.inputs(anchor).then(({ data }) => {
      if (disposed) return
      setInputs(data)
      setCurrent(previous => previous || initialReport(data.history, evaluationId))
    }).catch(error => { if (!disposed) setError(experimentError(error)) })
    return () => { disposed = true }
  }, [api, anchor, evaluationId])
  useEffect(() => {
    if (inputs) cache.set(cacheKey, inputs)
  }, [cache, cacheKey, inputs])
  function merge(report) {
    setInputs(previous => ({
      ...previous,
      history: [report, ...previous.history.filter(item => item.id !== report.id)]
        .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    }))
  }
  const active = inputs?.history.find(activeRun)?.id
  useEffect(() => {
    if (!active) return
    let disposed = false
    let timer
    async function poll() {
      try {
        const { data } = await api.report(active)
        if (disposed) return
        merge(data)
        setCurrent(previous => previous?.id === active && !(previous.status === 'stopping' && data.status === 'running') ? data : previous)
        if (!activeRun(data)) return
      } catch (error) {
        if (!disposed) setError(experimentError(error))
      }
      if (!disposed) timer = setTimeout(poll, 1500)
    }
    timer = setTimeout(poll, 1000)
    return () => { disposed = true; clearTimeout(timer) }
  }, [active, api])

  async function request(operation, update = false) {
    setBusy(true)
    setError('')
    try {
      const { data } = await operation(api)
      if (update) { merge(data); setCurrent(data) }
      return data
    } catch (error) {
      setError(experimentError(error))
      return undefined
    } finally { setBusy(false) }
  }

  return { api, inputs, current, setCurrent, busy, error, request, active }
}

export function useExperimentPreview(api, id, params) {
  const query = JSON.stringify(params)
  const [result, setResult] = useState(null)
  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    api.preview(id, JSON.parse(query), controller.signal).then(({ data }) => {
      if (!controller.signal.aborted) setResult({ id, query, data })
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ id, query, error: experimentError(error) })
    })
    return () => controller.abort()
  }, [api, id, query])
  return result?.id === id && result.query === query ? result : {}
}
