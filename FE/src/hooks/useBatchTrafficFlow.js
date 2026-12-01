import { useEffect, useRef, useState } from 'react'
import { dataScienceService } from '../services/dataScienceService'
import { extractErrorMessage } from '../features/scientist/utils/formatters'

export function useBatchTrafficFlow(groupId) {
  const [saved, setSaved] = useState(null)
  const [loading, setLoading] = useState(Boolean(groupId))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const [revision, setRevision] = useState(0)
  const pending = useRef(false)
  useEffect(() => {
    if (!groupId) return
    let cancelled = false
    dataScienceService.getLatestAggregation(groupId)
      .then((data) => { if (!cancelled) setSaved(data) })
      .catch((failure) => { if (!cancelled) setLoadError(extractErrorMessage(failure, 'Không tải được đường đếm đã lưu.')) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [groupId, revision])
  const save = async (line) => {
    if (!groupId || !line || pending.current) return false
    pending.current = true; setBusy(true); setError('')
    try {
      await dataScienceService.startAggregation(groupId, 60, line)
      return true
    } catch (failure) {
      setError(extractErrorMessage(failure, 'Không lưu được Traffic Flow cho batch.'))
      return false
    } finally { pending.current = false; setBusy(false) }
  }
  return { saved, loading, busy, error, loadError, save, reload: () => {
    setLoading(true); setLoadError(''); setRevision((value) => value + 1)
  } }
}
