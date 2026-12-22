import apiClient from './apiClient'

const path = (dataset, file) => `/eda/${dataset}/files/${file}/relationships/analyses`

export const relationshipEdaService = {
  async profile(dataset, file, session, signal) {
    const params = new URLSearchParams()
    if (session) params.append('session_ids', session)
    return (await apiClient.get(`/eda/${dataset}/files/${file}/relationships/variables`, { params, signal })).data
  },
  async start(dataset, file, config, signal) {
    return (await apiClient.post(path(dataset, file), config, { signal })).data
  },
  async status(dataset, file, jobId, signal) {
    return (await apiClient.get(`${path(dataset, file)}/${jobId}`, { signal })).data
  },
}
