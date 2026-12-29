import { useEffect, useState } from 'react'
import { relationshipEdaService } from '../services/relationshipEdaService'
import { pause } from '../services/univariateService'

export function useRelationshipProfile(datasetId, fileId, session, retry) {
  const [profile, setProfile] = useState({ loading: true })
  useEffect(() => {
    const controller = new AbortController()
    setProfile({ loading: true })
    relationshipEdaService.profile(datasetId, fileId, session, controller.signal).then((data) => {
      if (!controller.signal.aborted) setProfile({ data })
    }).catch(() => {
      if (!controller.signal.aborted) setProfile({ error: true })
    })
    return () => controller.abort()
  }, [datasetId, fileId, session, retry])
  return profile
}

export function useRelationshipJob(datasetId, fileId, config) {
  const [state, setState] = useState(null)
  useEffect(() => {
    if (!config) return
    const controller = new AbortController()
    async function run() {
      setState({ config, loading: true })
      try {
        let job = await relationshipEdaService.start(datasetId, fileId, config, controller.signal)
        while (!controller.signal.aborted) {
          const loading = ['QUEUED', 'RUNNING'].includes(job.status)
          setState({ config, loading, job, error: job.status === 'FAILED' })
          if (!loading) return
          await pause(controller.signal)
          job = await relationshipEdaService.status(datasetId, fileId, job.id, controller.signal)
        }
      } catch (error) {
        if (!controller.signal.aborted) setState({ config, error: true, statusCode: error.response?.status })
      }
    }
    run()
    return () => controller.abort()
  }, [datasetId, fileId, config])
  return config && state?.config === config ? state : { loading: Boolean(config) }
}
