import { useEffect, useRef, useState } from 'react'
import { runQuality } from '../services/qualityEdaService'

export function useQualityEda() {
  const request = useRef(null)
  const [state, setState] = useState({ busy: false, job: null, error: null })
  useEffect(() => () => request.current?.abort(), [])

  const run = async (configuration) => {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setState({ busy: true, job: null, error: null, preparing: true })
    try {
      const job = await runQuality({ ...configuration, signal: controller.signal,
        onStatus: (job, preparing) => {
          if (!controller.signal.aborted) setState({ busy: true, job, preparing, error: null })
        },
      })
      if (!controller.signal.aborted) setState({ busy: false, job, error: null })
    } catch (error) {
      if (!controller.signal.aborted) {
        setState({ busy: false, job: null, error: {
          status: error.response?.status, cachedOnly: configuration.cachedOnly,
        } })
      }
    } finally {
      request.current = null
    }
  }

  return { ...state, run }
}
