import { useMemo, useState } from 'react'
import { adminService } from '../services/adminService'
import { researchStatisticsService } from '../services/researchStatisticsService'
import { filterResearchStatistics } from '../features/admin/utils/researchStatistics'
import { useAdminPage, useAdminResource } from './useAdminData'

export function useAdminExperimentStatistics() {
  const [filters, setFilters] = useState({})
  const [source, setSource] = useState('research')
  const research = useAdminResource(researchStatisticsService.getCohort, {}, source === 'research')
  const exploration = useAdminPage(adminService.getExperimentStatistics, filters, source === 'exploratory')
  const resource = source === 'research' ? research : exploration
  // Never retain another source's numbers under the current source's label.
  const data = useMemo(() => source === 'research'
    ? filterResearchStatistics(research.data, filters) : exploration.data, [source, research.data, exploration.data, filters])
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
    resource, data, filters, groups, experiments, updateFilter, source,
    changeSource: (next) => {
      if (!['research', 'exploratory'].includes(next)) return
      setFilters({}); setSource(next)
    },
    reset: () => { setFilters({}); exploration.setPage(1) },
  }
}
