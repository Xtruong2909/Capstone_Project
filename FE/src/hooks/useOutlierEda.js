import { useEffect, useRef, useState } from 'react'
import { outlierEdaService } from '../services/outlierEdaService'
import { pause } from '../services/univariateService'

export function useOutlierEda(datasetId, fileId) {
  const active = useRef(null)
  const [state, setState] = useState({ busy: false, job: null, error: null })

  useEffect(() => () => active.current?.abort(), [])

  const run = async (options) => {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setState({ busy: true, job: null, error: null })
    try {
      let job = await outlierEdaService.start(datasetId, fileId, options, controller.signal)
      while (!controller.signal.aborted) {
        const busy = ['QUEUED', 'RUNNING'].includes(job.status)
        setState({ busy, job, error: null })
        if (!busy) break
        await pause(controller.signal)
        job = await outlierEdaService.status(datasetId, fileId, job.id, controller.signal)
      }
    } catch (error) {
      if (!controller.signal.aborted) setState({ busy: false, job: null, error: {
        status: error.response?.status, cachedOnly: options.cached_only,
      } })
    } finally {
      active.current = null
    }
  }
  return { ...state, run }
}

export function useOutlierDetails(datasetId, fileId, jobId, session, side, page) {
  const [state, setState] = useState({ loading: true, data: null, error: false })
  useEffect(() => {
    const controller = new AbortController()
    setState({ loading: true, data: null, error: false })
    outlierEdaService.details(datasetId, fileId, jobId, {
      session_id: session || undefined, side: side || undefined, page, limit: 25,
    }, controller.signal).then((data) => {
      if (!controller.signal.aborted) setState({ loading: false, data, error: false })
    }).catch(() => {
      if (!controller.signal.aborted) setState({ loading: false, data: null, error: true })
    })
    return () => controller.abort()
  }, [datasetId, fileId, jobId, session, side, page])
  return state
}
