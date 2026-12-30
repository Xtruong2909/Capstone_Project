import apiClient from './apiClient'
import { getScientistSession } from './scientistSession'

const path = (dataset, file) => `/eda/${dataset}/files/${file}/features`

function downloadBlob(data, filename) {
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function featureEdaService(dataset, file, version) {
  const base = path(dataset, file)
  const workspaces = getScientistSession().featureWorkspaces
  const id = JSON.stringify([base, version])
  const existing = workspaces.get(id)
  if (existing) return existing
  const stores = new Map()
  const service = {
    memory(key, create) {
      if (!stores.has(key)) {
        stores.set(key, create())
        if (stores.size > 64) stores.delete(stores.keys().next().value)
      }
      return stores.get(key)
    },
    async metadata(sessionId, signal) {
      return (await apiClient.get(`${base}/metadata`, {
        params: { session_id: sessionId || undefined }, signal,
      })).data
    },
    async trajectories(body, signal) { return (await apiClient.post(`${base}/trajectories`, body, { signal })).data },
    async line(body) { return (await apiClient.put(`${base}/lines`, body)).data },
    async removeLine(name) { await apiClient.delete(`${base}/lines`, { params: { name } }) },
    async flow(body, signal) { return (await apiClient.post(`${base}/flow`, body, { signal })).data },
    async status(id, signal) { return (await apiClient.get(`${base}/jobs/${id}`, { signal })).data },
    async rows(id, offset, limit, sessionId, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/rows`, { params: { offset, limit, session_id: sessionId }, signal })).data
    },
    async lags(id, offset, limit, sessionId, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/lags`, { params: { offset, limit, session_id: sessionId }, signal })).data
    },
    async dateSplit(id, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/date-split`, { signal })).data
    },
    async trainingSplit(id, train, validation) {
      return (await apiClient.post(`${base}/jobs/${id}/training-split`, {
        train_ratio: train / 100, validation_ratio: validation / 100,
      })).data
    },
    async dateSplitPearson(id, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/date-split/pearson`, { signal })).data
    },
    async dateSplitSpearman(id, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/date-split/spearman`, { signal })).data
    },
    async dateSplitMI(id, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/date-split/mi`, { signal })).data
    },
    async dateSplitRedundancy(id, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/date-split/redundancy`, { signal })).data
    },
    async rq1Summary(id, signal, k) {
      return (await apiClient.get(`${base}/jobs/${id}/date-split/rq1-summary`, { params: { k }, signal })).data
    },
    async downloadRq1Summary(id, k, format) {
      const { data } = await apiClient.get(`${base}/jobs/${id}/date-split/rq1-summary`, {
        params: { k, format }, responseType: 'blob',
      })
      downloadBlob(data, `rq1-summary.${format}`)
    },
    async download(id, sessionId, format = 'csv') {
      const { data } = await apiClient.get(`${base}/jobs/${id}/${format}`, {
        responseType: 'blob', params: { session_id: sessionId },
      })
      downloadBlob(data, `traffic-series.${format}`)
    },
  }
  workspaces.set(id, service)
  if (workspaces.size > 8) workspaces.delete(workspaces.keys().next().value)
  return service
}
