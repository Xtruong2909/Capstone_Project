import { useEffect, useMemo, useState } from 'react'
import { mayflyForestService } from '../services/mayflyForestService'
import { getScientistSession } from '../services/scientistSession'

export const isForestActive = run => ['queued', 'running', 'stopping'].includes(run?.status)

function errorMessage(error) {
  const detail = error.response?.data?.detail
  if (Array.isArray(detail)) return detail.map(item => item.loc.slice(1).join('.') + ': ' + item.msg).join(' · ')
  return typeof detail === 'string' ? detail : 'Không thể kết nối hoặc lưu thí nghiệm.'
}

export function useMayflyForest(groupId, preferredExperiment) {
  const api = useMemo(() => mayflyForestService(groupId), [groupId])
  const cache = getScientistSession().mayfly
  const cacheKey = `forest:${groupId}`
  const [state, setState] = useState(() => cache.get(cacheKey) ?? null)
  const [run, setRun] = useState(() => {
    const history = cache.get(cacheKey)?.history ?? []
    return history.find(isForestActive) ?? history.find(item => item.id === preferredExperiment) ?? null
  })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let cancelled = false
    Promise.all([api.datasets(), api.history()]).then(([datasets, history]) => {
      if (cancelled) return
      setState({ datasets: datasets.data, history: history.data })
      setRun(history.data.find(isForestActive) || history.data.find(run => run.id === preferredExperiment) || null)
    }).catch(error => { if (!cancelled) setError(errorMessage(error)) })
    return () => { cancelled = true }
  }, [api, preferredExperiment])
  useEffect(() => {
    if (state) cache.set(cacheKey, state)
  }, [cache, cacheKey, state])

  function showResult(result) {
    setRun(result)
    setState(previous => ({
      ...previous,
      history: [result, ...previous.history.filter(item => item.id !== result.id)]
        .sort((left, right) => right.created_at.localeCompare(left.created_at)),
    }))
  }
  const activeId = isForestActive(run) ? run.id : null
  useEffect(() => {
    if (!activeId) return
    let cancelled = false
    let timer
    async function poll() {
      try {
        const { data } = await api.progress(activeId)
        if (cancelled) return
        setRun(current => current?.id !== activeId || current.status === 'stopping' && data.status === 'running' ? current : data)
        setState(previous => ({
          ...previous, history: previous.history.map(item => item.id === data.id ? data : item),
        }))
        if (!isForestActive(data)) return
      } catch (error) {
        if (!cancelled) setError(errorMessage(error))
      }
      if (!cancelled) timer = setTimeout(poll, 1500)
    }
    timer = setTimeout(poll, 1000)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [activeId, api])

  async function request(operation, updateRun = false) {
    setBusy(true)
    setError('')
    try {
      const { data } = await operation(api)
      if (updateRun) showResult(data)
      return data
    } catch (error) {
      setError(errorMessage(error))
      return undefined
    } finally {
      setBusy(false)
    }
  }
  return { state, run, setRun, busy, error, request, active: state?.history.some(isForestActive) }
}
