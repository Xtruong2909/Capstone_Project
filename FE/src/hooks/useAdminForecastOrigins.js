import { useMemo, useState } from 'react'
import { adminService } from '../services/adminService'
import { useAdminResource } from './useAdminData'

export function useAdminForecastOrigins() {
  const catalog = useAdminResource(adminService.getForecastOriginExperiments)
  const [selection, setSelection] = useState({})
  const groups = useMemo(() => [...new Map((catalog.data || []).map(row =>
    [row.group_id, { id: row.group_id, name: row.group_name }])).values()], [catalog.data])
  const groupId = groups.some(row => row.id === selection.groupId) ? selection.groupId : groups[0]?.id || ''
  const experiments = (catalog.data || []).filter(row => row.group_id === groupId)
  // Catalog is ordered newest first within each batch.
  const experimentId = experiments.some(row => row.experiment_id === selection.experimentId)
    ? selection.experimentId : experiments[0]?.experiment_id || ''
  const params = { group_id: groupId, experiment_id: experimentId }
  const selectionMatches = selection.groupId === groupId
    && (!selection.experimentId || selection.experimentId === experimentId)
  if (selectionMatches && selection.sessionId) params.session_id = selection.sessionId
  if (selectionMatches && selection.originTime) params.origin_time = selection.originTime
  const analysis = useAdminResource(adminService.getForecastOrigins, params, Boolean(experimentId))
  return {
    catalog, analysis, groups, groupId, experiments, experimentId,
    selectGroup: groupId => setSelection({ groupId }),
    selectExperiment: experimentId => setSelection({ groupId, experimentId }),
    selectSession: sessionId => setSelection({ groupId, experimentId, sessionId }),
    selectOrigin: originTime => setSelection({
      groupId, experimentId, sessionId: analysis.data?.selected_session_id, originTime,
    }),
    reload: () => { catalog.reload(); analysis.reload() },
  }
}
