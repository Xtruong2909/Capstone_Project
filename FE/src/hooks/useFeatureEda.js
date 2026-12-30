import { useEffect, useState } from 'react'
import { pause } from '../services/univariateService'

export function useFeatureViewState(api, key, initialValue) {
  const view = api.memory('view', () => new Map())
  const [value, setValue] = useState(() => view.has(key) ? view.get(key) : initialValue)
  useEffect(() => { view.set(key, value) }, [view, key, value])
  return [value, setValue]
}

export function useFeatureDateSplit(api, jobId, mode = 'dateSplit', k) {
  const [state, setState] = useState({})
  const [revision, retry] = useState(0)
  const cache = api.memory('date-splits', () => new Map())
  const key = JSON.stringify([jobId, mode, k])
  useEffect(() => {
    if (!jobId || cache.has(key)) return
    const controller = new AbortController()
    api[mode](jobId, controller.signal, k).then((data) => {
      if (!controller.signal.aborted) {
        cache.set(key, data)
        if (cache.size > 24) cache.delete(cache.keys().next().value)
        setState({ key, revision, data })
      }
    }).catch((error) => {
      if (!controller.signal.aborted) setState({ key, revision, error: true, detail: error.response?.data?.detail })
    })
    return () => controller.abort()
  }, [api, jobId, revision, mode, k, cache, key])
  const result = cache.has(key) ? { data: cache.get(key) }
    : state.key === key && state.revision === revision ? state : { loading: true }
  return { ...result, reload: () => { cache.delete(key); retry((value) => value + 1) } }
}

export function useRq1Summary(api, jobId, k) {
  const summary = useFeatureDateSplit(api, jobId, 'rq1Summary', k)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState(false)
  async function action(task) {
    setBusy(true)
    setActionError(false)
    try { await task() } catch { setActionError(true) } finally { setBusy(false) }
  }
  const analyses = { date_split: 'dateSplit', pearson: 'dateSplitPearson', spearman: 'dateSplitSpearman',
    mi: 'dateSplitMI', redundancy: 'dateSplitRedundancy' }
  return { ...summary, busy, actionError,
    prepare: () => action(async () => {
      for (const key of summary.detail?.missing ?? []) await api[analyses[key]](jobId)
      summary.reload()
    }),
    download: (format) => action(() => api.downloadRq1Summary(jobId, summary.data.k, format)),
  }
}

export function useFeatureMetadata(api, session, reload) {
  const [state, setState] = useState({ loading: true })
  const cache = api.memory(`metadata:${reload}`, () => new Map())
  useEffect(() => {
    if (cache.has(session)) return
    const controller = new AbortController()
    api.metadata(session, controller.signal).then((data) => {
      if (!controller.signal.aborted) {
        const entry = { data, session, cache }
        cache.set(session, entry)
        setState(entry)
      }
    }).catch(() => {
      if (!controller.signal.aborted) setState({ error: true, session, cache })
    })
    return () => controller.abort()
  }, [api, session, cache])
  return cache.get(session) ?? (state.session === session && state.cache === cache ? state : { loading: true })
}

export function useFeatureTrajectory(api, request, retry, version) {
  const [state, setState] = useState({})
  const cache = api.memory(`trajectories:${version}`, () => new Map())
  const key = request ? JSON.stringify(request) : null
  useEffect(() => {
    if (!request) return
    const cached = cache.get(key)
    if (cached?.retry === retry) {
      // Record this as the last visible map, without contacting the API.
      cache.delete(key)
      cache.set(key, cached)
      setState(cached)
      return
    }
    const controller = new AbortController()
    api.trajectories(request, controller.signal).then((data) => {
      if (!controller.signal.aborted) {
        const entry = { key, retry, data, coordinates: request.coordinates, cache }
        cache.delete(key)
        cache.set(key, entry)
        if (cache.size > 24) cache.delete(cache.keys().next().value)
        setState(entry)
      }
    }).catch((error) => {
      if (!controller.signal.aborted) {
        setState({ key, retry, cache, error: error.response?.data?.detail || true })
      }
    })
    return () => controller.abort()
  }, [api, request, key, retry, cache])
  if (!request) return state.cache === cache ? { previous: state.data, previousCoordinates: state.coordinates } : {}
  const cached = cache.get(key)
  if (cached?.retry === retry) return cached
  if (state.cache === cache && state.key === key && state.retry === retry && state.error) return state
  return { loading: true, previous: state.cache === cache && state.coordinates === request.coordinates ? state.data : null }
}

export function useFeatureRun(api, request) {
  const [state, setState] = useState({})
  const completed = api.memory('completed-run', () => ({ current: null }))
  const cached = completed.current?.request === request ? completed.current : null
  useEffect(() => {
    if (!request || cached) return
    completed.current = null
    const controller = new AbortController()
    const { signal } = controller
    async function run() {
      setState({ request, busy: true, restoring: Boolean(request.cached_only) })
      try {
        let job = await api.flow(request, signal)
        while (!signal.aborted) {
          const busy = ['QUEUED', 'RUNNING'].includes(job.status)
          const next = { request, job, busy, error: job.status === 'FAILED' ? job.error : null }
          if (job.status === 'COMPLETED') completed.current = next
          setState(next)
          if (!busy) break
          await pause(signal)
          job = await api.status(job.id, signal)
        }
      } catch (error) {
          if (!signal.aborted) {
            if (request.cached_only && error.response?.status === 404) {
              setState({ request, missing: true })
            } else {
              setState({ request, error: error.response?.data?.detail || true })
            }
          }
      }
    }
    run()
    return () => controller.abort()
  }, [api, request, cached, completed])
  return cached ?? (request && state.request === request ? state : { busy: Boolean(request), restoring: Boolean(request?.cached_only) })
}

export function getCompletedFeatureRequest(api) {
  return api.memory('completed-run', () => ({ current: null })).current?.request ?? null
}

export function useFeatureRows(api, jobId, offset, limit, sessionId, previousSession, nextSession,
  kind = 'rows', revision = 0, recordings) {
  const store = api.memory(JSON.stringify(['pages', jobId, limit, kind, revision]), () => {
    const pages = new Map()
    const pending = new Map()
    const keyFor = (session, start) => JSON.stringify([session, start])
    function load(session, start) {
      const key = keyFor(session, start)
      if (pages.has(key)) return Promise.resolve(pages.get(key))
      if (!pending.has(key)) {
        pending.set(key, api[kind](jobId, start, limit, session).then((page) => {
          pages.set(key, page)
          if (pages.size > 48) pages.delete(pages.keys().next().value)
          return page
        }).finally(() => pending.delete(key)))
      }
      return pending.get(key)
    }
    return { load, peek: (session, start) => pages.get(keyFor(session, start)) }
  })
  const [last, setLast] = useState(null)
  const [failure, setFailure] = useState(null)
  useEffect(() => {
    // Warm ordinary batches once per job, without firing one request per recording at once.
    if (!recordings?.length || recordings.length > 40) return
    let active = true
    let next = 0
    async function warmPages() {
      while (active && next < recordings.length) {
        const { session_id: id } = recordings[next++]
        await store.load(id, 0).catch(() => {})
      }
    }
    for (let worker = 0; worker < Math.min(3, recordings.length); worker++) void warmPages()
    return () => { active = false }
  }, [store, recordings])
  useEffect(() => {
    let current = true
    store.load(sessionId, offset).then((data) => {
      if (!current) return
      setLast({ store, data, sessionId, offset })
      if (kind === 'lags' || recordings) {
        for (const start of [offset - limit, offset + limit]) {
          if (start >= 0 && start < data.total) store.load(sessionId, start).catch(() => {})
        }
      }
      for (const neighbor of [previousSession, nextSession]) {
        if (neighbor) store.load(neighbor, 0).catch(() => {})
      }
    }).catch(() => {
      if (current) setFailure({ store, sessionId, offset })
    })
    return () => { current = false }
  }, [store, offset, sessionId, previousSession, nextSession, kind, limit, recordings])
  const data = store.peek(sessionId, offset)
  if (data) return { data, sessionId, offset }
  const error = failure?.store === store && failure.sessionId === sessionId && failure.offset === offset
  return { loading: !error, error, previous: last?.store === store ? last : null }
}
