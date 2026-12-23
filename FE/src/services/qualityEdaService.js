import apiClient from './apiClient'
import { edaService } from './edaService'
import { pause } from './univariateService'

const path = (dataset, file) => `/eda/${encodeURIComponent(dataset)}/files/${encodeURIComponent(file)}/quality/analyses`
const active = (job) => ['QUEUED', 'RUNNING'].includes(job.status)

export async function runQuality({ dataset, file, selected, multiplier, cachedOnly, hint, signal, onStatus }) {
  if (cachedOnly) {
    const { data } = await apiClient.post(path(dataset, file), {
      session_ids: selected, multiplier, cached_only: true,
    }, { signal })
    return data
  }
  let profile = hint
  if (profile) {
    try {
      profile = await edaService.status(dataset, file, profile.id, signal)
    } catch (error) {
      if (![404, 409].includes(error.response?.status)) throw error
      profile = null
    }
  }
  if (!profile) {
    profile = await edaService.start(dataset, file, selected, signal, cachedOnly)
    while (active(profile)) {
      onStatus(profile, true)
      await pause(signal)
      profile = await edaService.status(dataset, file, profile.id, signal)
    }
  }
  if (profile.status !== 'COMPLETED') throw new Error('Data Understanding failed')
  let { data: job } = await apiClient.post(path(dataset, file), {
    session_ids: selected, multiplier, profile_id: profile.id, cached_only: cachedOnly,
  }, { signal })
  while (active(job)) {
    onStatus(job, false)
    await pause(signal)
    ;({ data: job } = await apiClient.get(`${path(dataset, file)}/${job.id}`, { signal }))
  }
  return job
}
