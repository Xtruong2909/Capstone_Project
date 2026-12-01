import { useEffect, useMemo, useRef, useState } from 'react'
import { calculateTrafficFlowPreview, getTrafficFlowPreview } from '../services/trafficFlowPreviewService'
import { crossingSpeed, summarizeCrossingSpeed } from '../services/trafficFlowSpeedMath.js'
import { trafficFlowErrorMessage as message } from '../services/trafficFlowRequest'
import { prepareFlowBatch } from './trafficFlowBatch'

const crossingCount = (row, direction) => direction === 'both' ? row.crossings : direction === 'forward' ? row.a_to_b : row.b_to_a

export function useTrafficFlowPreview(groupId, initialLine = null) {
  const [sessionId, updateSessionId] = useState('')
  const [source, setSource] = useState(null)
  const [line, setLine] = useState(null)
  const [result, setResult] = useState(null)
  const direction = 'both'
  const [error, setError] = useState('')
  const [isLoading, setLoading] = useState(true)
  const [isCalculating, setCalculating] = useState(false)
  const [anchor, setAnchor] = useState(null)
  const [isDrawing, setDrawing] = useState(false)
  const [batchResults, setBatchResults] = useState([])
  const [batchProgress, setBatchProgress] = useState({ running: false, completed: 0, total: 0 })
  const calculation = useRef(null)
  const batchController = useRef(null)
  const revision = useRef(0)
  const sharedLine = useRef(initialLine)
  const savedResults = useRef(new Map())
  const savedSources = useRef(new Map())
  const [selectionVersion, setSelectionVersion] = useState(0)

  useEffect(() => () => batchController.current?.abort(), [])

  useEffect(() => {
    const controller = new AbortController()
    const current = ++revision.current
    calculation.current?.abort()
    async function loadSession() {
      const data = savedSources.current.get(sessionId)
        || await getTrafficFlowPreview(sessionId, controller.signal, groupId)
      if (current !== revision.current) return
      savedSources.current.set(data.session.id, data)
      // Preserve one geographic A–B line across all sessions.
      const selectedLine = sharedLine.current || data.suggested_line
      sharedLine.current = selectedLine
      const cached = savedResults.current.get(data.session.id)
      if (cached) {
        setSource(data); setLine(selectedLine); setResult(cached); setLoading(false)
        return
      }
      // Keep the displayed session intact until its replacement is ready.
      // Only the initial visit needs the full-page placeholder.
      if (!sessionId) { setSource(data); setLine(selectedLine); setLoading(false) }
      setCalculating(true)
      const computed = await calculateTrafficFlowPreview(data.session.id, selectedLine, controller.signal, groupId)
      if (current === revision.current) {
        savedResults.current.set(data.session.id, computed)
        setSource(data); setLine(selectedLine); setResult(computed)
      }
    }
    loadSession().catch((failure) => {
      if (!controller.signal.aborted && current === revision.current) setError(message(failure))
    }).finally(() => {
      if (current === revision.current) { setLoading(false); setCalculating(false) }
    })
    return () => { controller.abort(); calculation.current?.abort() }
  }, [sessionId, groupId, selectionVersion])

  const setSessionId = (next) => {
    if ((!isLoading && next === source?.session.id) || batchProgress.running) return
    revision.current += 1
    calculation.current?.abort()
    const cachedSource = savedSources.current.get(next)
    const cachedResult = savedResults.current.get(next)
    if (cachedSource && cachedResult) {
      setSource(cachedSource); setResult(cachedResult); setLoading(false)
    } else {
      setLoading(true)
    }
    setError('')
    setCalculating(false); setDrawing(false); setAnchor(null)
    updateSessionId(next)
    setSelectionVersion((value) => value + 1)
  }

  const clearResults = () => {
    revision.current += 1
    calculation.current?.abort(); batchController.current?.abort()
    savedResults.current.clear()
    setBatchResults([]); setBatchProgress({ running: false, completed: 0, total: 0 })
    setResult(null); setError(''); setCalculating(false)
  }
  const changeLine = (next) => {
    clearResults()
    sharedLine.current = next
    setLine(next); setDrawing(false); setAnchor(null)
  }
  const startDrawing = () => {
    clearResults()
    setDrawing(true); setAnchor(null)
  }
  const selectPoint = (point) => {
    if (!isDrawing) return
    if (!anchor) { setAnchor(point); return }
    changeLine({ a: anchor, b: point }); setAnchor(null); setDrawing(false)
  }
  const calculate = async () => {
    if (!source || !line || isLoading || isCalculating || isDrawing || batchProgress.running) return
    const current = ++revision.current
    const controller = new AbortController()
    calculation.current?.abort(); calculation.current = controller
    setCalculating(true); setError('')
    try {
      const data = await calculateTrafficFlowPreview(source.session.id, line, controller.signal, groupId)
      if (revision.current === current) {
        savedResults.current.set(source.session.id, data)
        setResult(data)
      }
    } catch (failure) {
      if (!controller.signal.aborted && revision.current === current) setError(message(failure))
    } finally {
      if (revision.current === current) setCalculating(false)
    }
  }
  const calculateAll = async (retryFailed = false) => {
    if (!source || !line || isLoading || isCalculating || isDrawing || batchProgress.running) return
    const current = ++revision.current
    const controller = new AbortController()
    batchController.current = controller
    // Snapshot once; sequential requests keep Parquet memory use bounded.
    const fixedLine = structuredClone(line)
    const entries = prepareFlowBatch(source.sessions, batchResults, retryFailed)
    if (!retryFailed) savedResults.current.clear()
    setError(''); setBatchResults(entries)
    let completed = entries.filter((entry) => ['complete', 'error'].includes(entry.status)).length
    setBatchProgress({ running: true, completed, total: entries.length })
    for (const entry of entries) {
      if (controller.signal.aborted || current !== revision.current) break
      if (entry.status !== 'pending') continue
      entry.status = 'processing'
      setBatchResults(entries.map((item) => ({ ...item })))
      try {
        const data = await calculateTrafficFlowPreview(entry.session.id, fixedLine, controller.signal, groupId)
        if (controller.signal.aborted || current !== revision.current) break
        entry.status = 'complete'; entry.result = data
        savedResults.current.set(entry.session.id, data)
        if (entry.session.id === source.session.id) setResult(data)
        // The server just read this session, so load its small map response while
        // it is warm. Selecting a completed session can then render immediately.
        if (!savedSources.current.has(entry.session.id)) {
          try {
            const mapSource = await getTrafficFlowPreview(entry.session.id, controller.signal, groupId)
            if (controller.signal.aborted || current !== revision.current) break
            savedSources.current.set(entry.session.id, mapSource)
          } catch {
            // A map preview failure does not invalidate a successful count.
            // It is retried if the user later selects this session.
          }
        }
      } catch (failure) {
        if (controller.signal.aborted || current !== revision.current) break
        entry.status = 'error'; entry.error = message(failure)
      }
      completed += 1
      setBatchResults(entries.map((item) => ({ ...item })))
      setBatchProgress({ running: true, completed, total: entries.length })
    }
    if (current === revision.current) {
      setBatchResults(entries.map((entry) => ({ ...entry, status: entry.status === 'processing' ? 'cancelled' : entry.status })))
      setBatchProgress({ running: false, completed, total: entries.length })
    }
  }
  const rows = useMemo(() => (result?.minutes || []).map((row) => {
    const count = crossingCount(row, direction)
    const speed = crossingSpeed(row, direction)
    return { ...row, displayedCrossings: count, displayedFlow: row.traffic_flow == null ? null : count,
      displayedSpeed: speed.meanSpeed, displayedSpeedSamples: speed.speedSamples }
  }), [result, direction])
  const sessionResults = useMemo(() => batchResults.map((entry) => {
    if (!entry.result) return entry
    const usable = entry.result.minutes.filter((row) => row.traffic_flow != null)
    return { ...entry,
      ...summarizeCrossingSpeed(entry.result.minutes, direction),
      total: entry.result.minutes.reduce((sum, row) => sum + crossingCount(row, direction), 0),
      completeMinutes: usable.length,
      meanFlow: usable.length ? usable.reduce((sum, row) => sum + crossingCount(row, direction), 0) / usable.length : null,
    }
  }), [batchResults, direction])
  const total = rows.reduce((sum, row) => sum + row.displayedCrossings, 0)
  const selectedSpeed = summarizeCrossingSpeed(result?.minutes || [], direction)
  const isSwitching = Boolean(source && sessionId && sessionId !== source.session.id && isLoading)
  const pendingSession = source?.sessions.find((item) => item.id === sessionId)
  return { source, line, result, rows, total, direction, sessionId, setSessionId,
    error, isLoading, isCalculating, isSwitching, pendingSession, isDrawing, anchor, startDrawing, selectPoint,
    changeLine, calculate, calculateAll: () => calculateAll(), retryFailed: () => calculateAll(true), sessionResults, batchProgress, selectedSpeed,
    stopBatch: () => batchController.current?.abort() }
}
