import { useMemo, useState } from 'react'
import { researchStatisticsService } from '../services/researchStatisticsService'
import { filterResearchStatistics } from '../features/admin/utils/researchStatistics'
import { useAdminResource } from './useAdminData'

export function useAdminExperimentStatistics() {
  const [filters, setFilters] = useState({})
  const resource = useAdminResource(researchStatisticsService.getCohort)
  const data = useMemo(() => filterResearchStatistics(resource.data, filters), [resource.data, filters])
  const groups = useMemo(() => [...new Map((data?.experiments || []).map((row) =>
    [row.group_id, { id: row.group_id, name: row.group_name }])).values()], [data])
  const experiments = (data?.experiments || []).filter((row) => !filters.group_id || row.group_id === filters.group_id)
  const updateFilter = (name, value) => {
    if (!['group_id', 'experiment_id', 'model_type', 'horizon'].includes(name)) return
    setFilters((current) => {
      const next = { ...current }
      if (value) next[name] = value
      else delete next[name]
      if (name === 'group_id') delete next.experiment_id
      return next
    })
  }
  return {
    resource, data, filters, groups, experiments, updateFilter,
    reset: () => setFilters({}),
  }
}
