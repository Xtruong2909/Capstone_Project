import { useEffect, useRef, useState } from 'react'
import { downloadTrafficFlowAudit, getTrafficFlowAudit } from '../services/trafficFlowPreviewService'
import { compareFlowAudit, validAuditCount as validCount } from '../services/trafficFlowAuditMath.js'

const EMPTY_REVIEW = { forward: '', reverse: '', reviewer: '', reference: '', referenceType: 'trajectory', independentlyCounted: false, coverageChecked: false }

export function useTrafficFlowAudit(result, groupId) {
  const [minute, updateMinute] = useState(() => (result.minutes.find((row) => row.complete) || result.minutes[0])?.timestamp || '')
  const [audit, setAudit] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [form, setForm] = useState({ ...EMPTY_REVIEW })
  const [review, setReview] = useState(null)
  const [seconds, setSeconds] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [trackId, setTrackId] = useState('')
  const [reload, setReload] = useState(0)
  const revision = useRef(0)
  const playhead = useRef(0)
  const { session_id: sessionId, line } = result
  const lineKey = JSON.stringify(line)

  useEffect(() => {
    if (!minute) return
    const controller = new AbortController()
    const current = ++revision.current
    getTrafficFlowAudit(sessionId, JSON.parse(lineKey), minute, controller.signal, groupId).then((data) => {
      if (current !== revision.current) return
      setAudit(data)
      try {
        const key = `flow-file-audit:${sessionId}:${data.source_revision}:${data.algorithm_version}:${lineKey}:${minute}`
        const saved = JSON.parse(localStorage.getItem(key) || 'null')
        if (saved?.referenceType === 'trajectory' && validCount(saved.forward) && validCount(saved.reverse) && saved.independentlyCounted
          && saved.reviewer?.trim() && saved.reference?.trim()) { setForm(saved); setReview(saved) }
      } catch { /* Missing storage never creates a successful review. */ }
    }).catch((failure) => {
      if (!controller.signal.aborted && current === revision.current) setError(typeof failure.response?.data?.detail === 'string' ? failure.response.data.detail : 'Không tải được dữ liệu kiểm chứng. Hãy thử lại.')
    }).finally(() => { if (current === revision.current) setLoading(false) })
    return () => controller.abort()
  }, [sessionId, lineKey, minute, reload, groupId])

  useEffect(() => {
    if (!playing) return
    const timer = setInterval(() => {
      const next = Math.min(62, playhead.current + .1 * speed)
      playhead.current = next; setSeconds(next)
      if (next >= 62) setPlaying(false)
    }, 100)
    return () => clearInterval(timer)
  }, [playing, speed])

  const seek = (value) => { playhead.current = value; setSeconds(value) }
  const resetAudit = () => {
    revision.current += 1
    setLoading(true); setError(''); setAudit(null); setReview(null)
    setForm({ ...EMPTY_REVIEW }); seek(0); setPlaying(false); setTrackId('')
  }

  const updateForm = (field, value) => {
    setForm((previous) => ({ ...previous, [field]: value }))
    setReview(null)
    if (audit) {
      try { localStorage.removeItem(`flow-file-audit:${sessionId}:${audit.source_revision}:${audit.algorithm_version}:${lineKey}:${minute}`) } catch { /* Storage is optional. */ }
    }
  }
  const canCompare = validCount(form.forward) && validCount(form.reverse) && form.reviewer.trim() && form.reference.trim() && form.independentlyCounted
  const compare = () => {
    if (!audit || !canCompare) return
    const record = { ...form, reviewedAt: new Date().toISOString() }
    setReview(record)
    try {
      localStorage.setItem(`flow-file-audit:${sessionId}:${audit.source_revision}:${audit.algorithm_version}:${lineKey}:${minute}`, JSON.stringify(record))
    } catch { setError('Không lưu được vào trình duyệt; bạn vẫn có thể tải biên bản JSON.') }
  }
  const comparison = compareFlowAudit(audit, review)
  return { minute, setMinute: (value) => { if (value !== minute) { resetAudit(); updateMinute(value) } }, audit, loading, error, form, review, updateForm, canCompare, compare, comparison,
    seconds, setSeconds: seek, playing, setPlaying, speed, setSpeed, trackId, setTrackId,
    reloadAudit: () => { resetAudit(); setReload((value) => value + 1) },
    jumpToEvent: (event) => { setPlaying(false); setTrackId(event.track_id); seek((new Date(event.timestamp)-new Date(minute))/1000) },
    exportAudit: () => audit && downloadTrafficFlowAudit({ format: 'traffic-flow-file-audit/v2', exportedAt: new Date().toISOString(),
      audit, humanReview: review, comparison,
      scope: 'Geometric counting verification on pNEUMA file trajectories, for this selected minute, line and counting rules. Independent implementations compare event identities, times and directions.' }) }
}
