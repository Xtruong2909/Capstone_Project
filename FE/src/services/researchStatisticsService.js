import apiClient from './apiClient'
import { RESEARCH_STUDIES } from '../features/admin/utils/researchStudyManifest'
import { buildResearchStatistics } from '../features/admin/utils/researchStatistics'

const baseURL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1').replace(/\/v1\/?$/, '')

export const researchStatisticsService = {
  async getCohort(_, signal) {
    const records = []
    // Bound request concurrency; filters are applied locally after this load.
    for (let start = 0; start < RESEARCH_STUDIES.length; start += 2) {
      const chunk = await Promise.all(RESEARCH_STUDIES.slice(start, start + 2).map(async (entry) => {
        const [experiment, split] = await Promise.all([
          apiClient.get(`/model-training/experiments/${entry.experiment_id}`, { baseURL, signal }),
          apiClient.get(`/train-test-splits/${entry.split_id}`, { baseURL, signal }),
        ])
        return { experiment: experiment.data, split: split.data }
      }))
      records.push(...chunk)
    }
    return buildResearchStatistics(RESEARCH_STUDIES, records)
  },
}
