import { useCallback, useEffect, useRef, useState } from 'react'
import { pause, univariateService } from '../services/univariateService'

export function useUnivariateAnalysis() {
  const [profiles, setProfiles] = useState([])
  const [job, setJob] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const request = useRef(null)

  useEffect(() => () => request.current?.abort(), [])

  const execute = useCallback(async (action, work) => {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setBusy(action)
    setError(null)
    try {
      await work(controller.signal)
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError({ status: failure.response?.status, detail: failure.response?.data?.detail, action })
      }
    } finally {
      if (request.current === controller) request.current = null
      if (!controller.signal.aborted) setBusy(null)
    }
  }, [])

  const reset = useCallback(() => {
    request.current?.abort()
    request.current = null
    setBusy(null)
    setProfiles([])
    setJob(null)
    setError(null)
  }, [])

  const prepare = useCallback((scope) => execute('profile', async (signal) => {
    setProfiles([])
    setJob(null)
    const profile = await univariateService.profile(scope, signal)
    if (!signal.aborted) setProfiles([profile])
  }), [execute])

  const run = (configuration) => execute(configuration.cached_only ? 'cache' : 'analysis', async (signal) => {
    setJob(null)
    let next = await univariateService.start(configuration, signal)
    while (!signal.aborted) {
      setJob(next)
      if (!['QUEUED', 'RUNNING'].includes(next.status)) break
      await pause(signal)
      next = await univariateService.status(next.id, signal)
    }
  })

  return { profiles, job, busy, error, reset, prepare, run }
}
