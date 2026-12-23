import apiClient from './apiClient'

const path = (datasetId, fileId) =>
  `/eda/${encodeURIComponent(datasetId)}/files/${encodeURIComponent(fileId)}/outliers/analyses`

export const outlierEdaService = {
  async start(datasetId, fileId, options, signal) {
    return (await apiClient.post(path(datasetId, fileId), options, { signal })).data
  },
  async status(datasetId, fileId, jobId, signal) {
    return (await apiClient.get(`${path(datasetId, fileId)}/${jobId}`, { signal })).data
  },
  async details(datasetId, fileId, jobId, params, signal) {
    return (await apiClient.get(`${path(datasetId, fileId)}/${jobId}/details`, { params, signal })).data
  },
}
