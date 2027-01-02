import apiClient from './apiClient'

const path = (datasetId, fileId) => `/eda/${encodeURIComponent(datasetId)}/files/${encodeURIComponent(fileId)}`

export const edaService = {
  async source(datasetId, fileId, signal, trafficWorkflow = false) {
    return (await apiClient.get(path(datasetId, fileId), { signal, params: { traffic_workflow: trafficWorkflow || undefined } })).data
  },
  async start(datasetId, fileId, sessionIds, signal, cachedOnly) {
    return (await apiClient.post(`${path(datasetId, fileId)}/analyses`, {
      session_ids: sessionIds,
      cached_only: cachedOnly,
    }, { signal })).data
  },
  async status(datasetId, fileId, jobId, signal) {
    return (await apiClient.get(`${path(datasetId, fileId)}/analyses/${encodeURIComponent(jobId)}`, { signal })).data
  },
}
