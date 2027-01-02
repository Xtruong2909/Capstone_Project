import apiClient from './apiClient'
import { getScientistSession } from './scientistSession'

const path = (dataset, file) => `/eda/${dataset}/files/${file}/features`

export async function requestTrafficTarget(dataset, file, jobId, action, body) {
  return (await apiClient.post(`${path(dataset, file)}/jobs/${jobId}/traffic-target/${action}`, body)).data
}

export async function requestSampleAlignment(dataset, file, jobId, targetId, action, signal) {
  const route = `${path(dataset, file)}/jobs/${jobId}/traffic-alignment/${targetId}`
  return (await (action ? apiClient.post(`${route}/${action}`, null, { signal }) : apiClient.get(route, { signal }))).data
}

export async function requestExpandingSplit(dataset, file, jobId, targetId, action, body, signal) {
  const route = `${path(dataset, file)}/jobs/${jobId}/traffic-expanding-split/${targetId}`
  return (await (action ? apiClient.post(`${route}/${action}`, body, { signal }) : apiClient.get(route, { signal }))).data
}

export async function requestTrafficPreprocessing(dataset, file, jobId, targetId, splitId, action, method, signal) {
  const route = `${path(dataset, file)}/jobs/${jobId}/traffic-preprocessing/${targetId}/${splitId}`
  return (await (action ? apiClient.post(`${route}/${action}`, { method }, { signal }) : apiClient.get(route, { signal }))).data
}

export async function requestTrafficModelConfiguration(dataset, file, jobId, targetId, splitId, method, action, body, signal) {
  const route = `${path(dataset, file)}/jobs/${jobId}/traffic-model-config/${targetId}/${splitId}/${method}`
  return (await (action ? apiClient.post(`${route}/${action}`, body, { signal }) : apiClient.get(route, { signal }))).data
}

export async function requestTrafficTuning({ datasetId, fileId, jobId, targetId, splitId, method, configId },
  { runId, group, operation, groups, signal } = {}) {
  const route = `${path(datasetId, fileId)}/jobs/${jobId}/traffic-tuning/${targetId}/${splitId}/${method}/${configId}`
  const options = { signal, params: { run_id: runId || undefined, group: group || undefined } }
  return (await (operation ? apiClient.post(`${route}/${operation}`, groups ? { groups } : null, options)
    : apiClient.get(route, options))).data
}

export async function requestTrafficFinalTraining({ datasetId, fileId, jobId, targetId, splitId, method, configId, runId },
  { operation, groups, signal } = {}) {
  const route = `${path(datasetId, fileId)}/jobs/${jobId}/traffic-final/${targetId}/${splitId}/${method}/${configId}/${runId}`
  return (await (operation ? apiClient.post(`${route}/${operation}`, groups?.length ? { groups } : null, { signal })
    : apiClient.get(route, { signal }))).data
}

export async function requestTrafficTestPrediction({ datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId },
  { choice, run, signal } = {}) {
  const route = `${path(datasetId, fileId)}/jobs/${jobId}/traffic-test/${targetId}/${splitId}/${method}/${configId}/${runId}/${finalId}`
  const options = { signal, params: { choice: choice || undefined } }
  return (await (run ? apiClient.post(route, null, options) : apiClient.get(route, options))).data
}

export async function requestTrafficEvaluation({ datasetId, fileId, jobId, targetId, splitId, method, configId, runId, finalId },
  { action, signal } = {}) {
  const route = `${path(datasetId, fileId)}/jobs/${jobId}/traffic-evaluation/${targetId}/${splitId}/${method}/${configId}/${runId}/${finalId}`
  return (await (action ? apiClient.post(`${route}/${action}`, null, { signal }) : apiClient.get(route, { signal }))).data
}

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
    async temporalOverview(id, signal) { return (await apiClient.get(`${base}/jobs/${id}/temporal`, { signal })).data },
    async fixedInputStepsSource(id, signal) {
      return (await apiClient.get(`${base}/jobs/${id}/fixed-input-steps`, { signal })).data
    },
    async fixedInputSteps(id, action, steps, signal) {
      return (await apiClient.post(`${base}/jobs/${id}/fixed-input-steps/${action}`, { input_steps: steps }, { signal })).data
    },
    async temporalAction(id, action, body, signal) {
      return (await apiClient.post(`${base}/jobs/${id}/temporal/${action}`, body, { signal })).data
    },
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
