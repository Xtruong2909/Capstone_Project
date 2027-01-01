import apiClient from './apiClient'

export function mayflyForestService(groupId) {
  const base = '/ds/mayfly/' + encodeURIComponent(groupId) + '/forest'
  const experiment = id => base + '/experiments/' + id
  return {
    datasets: () => apiClient.get(base + '/datasets'),
    history: () => apiClient.get(base + '/experiments'),
    loadConfig: id => apiClient.get(base + '/config/' + id),
    validate: config => apiClient.post(base + '/validate', config),
    saveConfig: config => apiClient.post(base + '/config', config),
    train: config => apiClient.post(base + '/experiments', { ...config, confirmed: true }),
    progress: id => apiClient.get(experiment(id)),
    stop: id => apiClient.post(experiment(id) + '/stop'),
    saveModel: (id, key) => apiClient.post(experiment(id) + '/' + key + '/save'),
    confirm: id => apiClient.post(experiment(id) + '/confirm'),
  }
}
