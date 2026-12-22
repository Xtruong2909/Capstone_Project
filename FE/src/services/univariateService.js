import apiClient from './apiClient'
import { edaService } from './edaService'

export const univariateService = {
  async profile(scope, signal) {
    const { dataset_id: dataset, file_id: file, session_ids: sessions } = scope
    const loadVariables = async (id) => {
      const params = new URLSearchParams()
      sessions?.forEach((session) => params.append('session_ids', session))
      const path = `/eda/${dataset}/files/${file}/univariate/variables/${id}`
      const response = await apiClient.get(path, { signal, params })
      return { ...scope, profile_id: id, variables: response.data }
    }
    if (scope.profile_id) {
      try {
        return await loadVariables(scope.profile_id)
      } catch (error) {
        if (![404, 409, 422].includes(error.response?.status)) throw error
      }
    }
    let job = await edaService.start(dataset, file, sessions, signal, false)
    while (job.status === 'QUEUED' || job.status === 'RUNNING') {
      await pause(signal)
      job = await edaService.status(dataset, file, job.id, signal)
    }
    if (job.status !== 'COMPLETED') throw new Error(job.error || 'Data Understanding failed')
    return loadVariables(job.id)
  },
  async start(configuration, signal) {
    return (await apiClient.post('/eda/univariate/analyses', configuration, { signal })).data
  },
  async status(id, signal) {
    return (await apiClient.get(`/eda/univariate/analyses/${id}`, { signal })).data
  },
}

export function pause(signal) {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(signal.reason)
      return
    }
    const abort = () => {
      clearTimeout(timer)
      reject(signal.reason)
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', abort)
      resolve()
    }, 1500)
    signal.addEventListener('abort', abort, { once: true })
  })
}
