import { useEffect, useRef, useState } from 'react'
import { edaService } from '../services/edaService'
import { getScientistSession } from '../services/scientistSession'

export function useScientistEda(datasetId, fileId, trafficWorkflow = false) {
  const sources = getScientistSession().edaSources
  const sourceKey = JSON.stringify([datasetId, fileId, trafficWorkflow])
  const [source, setSource] = useState(() => sources.get(sourceKey) ?? null)
  const [job, setJob] = useState(null)
  const [loading, setLoading] = useState(() => !sources.has(sourceKey))
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState(null)
  const startRequest = useRef(null)

  useEffect(() => {
    const controller = new AbortController()
    edaService.source(datasetId, fileId, controller.signal, trafficWorkflow)
      .then((data) => {
        if (controller.signal.aborted) return
        sources.set(sourceKey, data)
        if (sources.size > 24) sources.delete(sources.keys().next().value)
        setSource(data)
      })
      .catch((failure) => {
        if (controller.signal.aborted) return
        const status = failure.response?.status || 0
        if ([401, 403, 404].includes(status)) {
          sources.delete(sourceKey)
          setSource(null)
        }
        setError(status)
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => {
      controller.abort()
      startRequest.current?.abort()
    }
  }, [datasetId, fileId, sourceKey, sources, trafficWorkflow])

  const jobId = job?.id
  const running = job?.status === 'QUEUED' || job?.status === 'RUNNING'
  useEffect(() => {
    if (!jobId || !running) return
    const controller = new AbortController()
    let timer
    const poll = async () => {
      try {
        const next = await edaService.status(datasetId, fileId, jobId, controller.signal)
        if (!controller.signal.aborted) {
          setJob(next)
          if (next.status === 'QUEUED' || next.status === 'RUNNING') timer = setTimeout(poll, 1800)
        }
      } catch (failure) {
        if (!controller.signal.aborted) {
          setError(failure.response?.status || 0)
          setJob(null)
        }
      }
    }
    timer = setTimeout(poll, 1000)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [datasetId, fileId, jobId, running])

  const run = async (sessionIds, cachedOnly = false) => {
    if (startRequest.current || running) return
    const controller = new AbortController()
    startRequest.current = controller
    setStarting(true)
    setError(null)
    setJob(null)
    try {
      const response = await edaService.start(datasetId, fileId, sessionIds, controller.signal, cachedOnly)
      if (!controller.signal.aborted) setJob(response)
    } catch (failure) {
      if (!controller.signal.aborted) {
        const status = failure.response?.status
        setError(cachedOnly && status === 404 ? 'no-saved-result' : status || 0)
      }
    } finally {
      if (!controller.signal.aborted) setStarting(false)
      startRequest.current = null
    }
  }

  return { source, job, loading, busy: starting || running, error, run }
}
