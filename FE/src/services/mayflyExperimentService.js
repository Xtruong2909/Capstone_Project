import apiClient from './apiClient'

export function mayflyExperimentService(groupId) {
  const base = '/ds/mayfly/' + encodeURIComponent(groupId) + '/evaluation-workflow'
  const run = id => base + '/runs/' + id
  return {
    inputs: anchor => apiClient.get(base + '/inputs/' + anchor),
    completedEvaluations: signal => apiClient.get(base + '/completed-evaluations', { signal }),
    loadConfig: (stage, anchor) => apiClient.get(base + '/configs/' + anchor + '/' + stage),
    saveConfig: (stage, config) => apiClient.post(base + '/configs/' + stage, config),
    validate: (stage, config) => apiClient.post(base + '/validate/' + stage, config),
    run: (stage, config) => apiClient.post(run(stage), { config, confirmed: true }),
    report: id => apiClient.get(run(id)),
    update: (id, action) => apiClient.post(run(id) + '/' + action),
    preview: (id, { models, ...params }, signal) => {
      const query = new URLSearchParams()
      for (const [key, value] of Object.entries(params)) if (value !== '' && value != null) query.set(key, value)
      for (const model of models || []) query.append('models', model)
      return apiClient.get(run(id) + '/preview', { params: query, signal })
    },
    csv: id => apiClient.get(run(id) + '/csv', { responseType: 'blob' }),
  }
}

export function experimentError(error) {
  const detail = error.response?.data?.detail
  if (Array.isArray(detail)) return detail.map(item => item.loc?.join('.') + ': ' + item.msg).join(' · ')
  return typeof detail === 'string' ? detail : 'Không thể xử lý yêu cầu Mayfly.'
}
