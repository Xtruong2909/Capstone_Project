import apiClient from './apiClient'

export function normalizationService(groupId) {
  const path = '/ds/mayfly/' + encodeURIComponent(groupId) + '/normalization'
  const runPath = id => path + '/' + encodeURIComponent(id)
  return {
    run: settings => apiClient.post(path, settings),
    save: id => apiClient.post(runPath(id) + '/save'),
    load: (id, signal) => apiClient.get(runPath(id), { signal }),
    column: (id, params, signal) => apiClient.get(runPath(id) + '/column', { params, signal }),
  }
}
