import { useCallback, useEffect, useState } from 'react'
import { engineerService } from '../services/engineerService'
import { adminError } from './useAdminData'

export function useEngineerQuality(groupId) {
  const [report, setReport] = useState(null)
  const [issues, setIssues] = useState({ items: [], total: 0, page: 1, page_size: 10 })
  const [severityFilter, setSeverityFilter] = useState('')
  const [loading, setLoading] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')

  const loadIssues = useCallback(async (checkId, { page = 1, severity = '' } = {}) => {
    if (!groupId || !checkId) return
    try {
      const data = await engineerService.getQualityIssues({
        group_id: groupId,
        check_id: checkId,
        page,
        page_size: 10,
        ...(severity ? { severity } : {}),
      })
      setIssues({
        items: data.issues || [],
        total: data.total || 0,
        page: data.page || page,
        page_size: data.page_size || 10,
      })
    } catch (err) {
      setError(adminError(err))
    }
  }, [groupId])

  const loadLatest = useCallback(async () => {
    if (!groupId) return
    setLoading(true)
    setError('')
    try {
      const data = await engineerService.getLatestQualityCheck({ group_id: groupId })
      if (data && data.check_id) {
        setReport(data)
        await loadIssues(data.check_id, { page: 1, severity: severityFilter })
      } else {
        setReport(null)
        setIssues({ items: [], total: 0, page: 1, page_size: 10 })
      }
    } catch (err) {
      setError(adminError(err))
    } finally {
      setLoading(false)
    }
  }, [groupId, loadIssues, severityFilter])

  useEffect(() => {
    loadLatest()
  }, [loadLatest])

  const runCheck = useCallback(async () => {
    if (!groupId || running) return
    setRunning(true)
    setError('')
    try {
      const data = await engineerService.runQualityCheck(groupId)
      setReport(data)
      if (data?.check_id) {
        await loadIssues(data.check_id, { page: 1, severity: severityFilter })
      }
    } catch (err) {
      setError(adminError(err))
    } finally {
      setRunning(false)
    }
  }, [groupId, running, loadIssues, severityFilter])

  const changeSeverity = useCallback((nextSeverity) => {
    setSeverityFilter(nextSeverity)
    if (report?.check_id) {
      loadIssues(report.check_id, { page: 1, severity: nextSeverity })
    }
  }, [report?.check_id, loadIssues])

  const changePage = useCallback((nextPage) => {
    if (report?.check_id) {
      loadIssues(report.check_id, { page: nextPage, severity: severityFilter })
    }
  }, [report?.check_id, loadIssues, severityFilter])

  return {
    report,
    issues,
    severityFilter,
    loading,
    running,
    error,
    runCheck,
    reload: loadLatest,
    changeSeverity,
    changePage,
  }
}
