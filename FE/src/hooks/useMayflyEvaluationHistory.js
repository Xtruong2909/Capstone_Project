import { useEffect, useState } from 'react'
import { experimentError, mayflyExperimentService } from '../services/mayflyExperimentService'
import { isMayflyAssessmentGroup } from '../features/scientist/utils/mayflyAssessment'

export function useMayflyEvaluationHistory(groups, groupId, enabled) {
  const groupIds = enabled ? groups
    .filter(group => isMayflyAssessmentGroup(group) && (!groupId || group.group_id === groupId))
    .map(group => group.group_id).sort().join(',') : ''
  const [version, setVersion] = useState(0)
  const [response, setResponse] = useState(null)
  useEffect(() => {
    if (!groupIds) return
    const controller = new AbortController()
    Promise.allSettled(groupIds.split(',').map(async id => {
      const { data } = await mayflyExperimentService(id).completedEvaluations(controller.signal)
      return data.map(item => ({ ...item, groupId: id }))
    })).then(results => {
      if (controller.signal.aborted) return
      const failed = results.find(item => item.status === 'rejected')
      setResponse({
        groupIds, version,
        items: results.flatMap(item => item.status === 'fulfilled' ? item.value : []),
        error: failed ? experimentError(failed.reason) : '',
      })
    })
    return () => controller.abort()
  }, [groupIds, version])
  const current = response?.groupIds === groupIds ? response : null
  return {
    items: current?.items ?? [],
    loading: Boolean(groupIds && current?.version !== version),
    error: current?.version === version ? current.error : '',
    reload: () => setVersion(value => value + 1),
  }
}
