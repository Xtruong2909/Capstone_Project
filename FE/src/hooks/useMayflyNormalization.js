import { useEffect, useMemo, useState } from 'react'
import { normalizationService } from '../services/mayflyNormalizationService'
import { getScientistSession } from '../services/scientistSession'

const DEFAULTS = { percentile: 99.97, scope: 'volume', scale: '0:1' }
const message = error => {
  const detail = error.response?.data?.detail
  return typeof detail === 'string' ? detail : 'Không thể xử lý yêu cầu. Kiểm tra kết nối và cấu hình Mayfly.'
}

export function useMayflyNormalization(groupId, detector, savedId, onSave) {
  const api = useMemo(() => normalizationService(groupId), [groupId])
  const cache = getScientistSession().mayfly
  const cacheKey = `normalization:${groupId}:${detector}:${savedId}`
  const cached = savedId ? cache.get(cacheKey) : null
  const [options, setOptions] = useState(() => cached?.settings ?? DEFAULTS)
  const [result, setResult] = useState(() => cached ?? null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [ran, setRan] = useState(() => Boolean(cached))
  useEffect(() => {
    if (savedId && result?.run_id === savedId) cache.set(cacheKey, result)
  }, [cache, cacheKey, result, savedId])
  useEffect(() => {
    if (!savedId) return
    const controller = new AbortController()
    setBusy('Đang tải kết quả…')
    api.load(savedId, controller.signal).then(({ data }) => {
      if (controller.signal.aborted) return
      if (data.settings.detector !== detector) throw new Error()
      setOptions(data.settings)
      setResult(data)
      setRan(true)
    }).catch(e => { if (!controller.signal.aborted) setError(message(e)) })
      .finally(() => { if (!controller.signal.aborted) setBusy('') })
    return () => controller.abort()
  }, [api, savedId, detector])

  function change(patch) {
    setOptions(patch ? { ...options, ...patch } : DEFAULTS)
    setResult(null)
    setError('')
    if (savedId) onSave(null)
  }
  async function execute(save = false) {
    setError('')
    setBusy(save ? 'Đang lưu…' : 'Đang xử lý A1, A2 và A3…')
    if (!save) {
      setResult(null)
      setRan(true)
      if (savedId) onSave(null)
    }
    try {
      const { data } = save ? await api.save(result.run_id)
        : await api.run({ ...options, detector, percentile: options.scope === 'none' ? DEFAULTS.percentile : Number(options.percentile) })
      setResult(data)
      if (save) onSave(data.run_id)
    } catch (e) {
      setError(message(e))
    } finally { setBusy('') }
  }
  return { api, options, change, execute, error, busy, ran, result,
    saved: Boolean(result && result.run_id === savedId) }
}

export function useNormalizedColumn(api, id, config, side, index, offset) {
  const [response, setResponse] = useState(null)
  const key = [id, config, side, index, offset].join('/')
  useEffect(() => {
    const controller = new AbortController()
    api.column(id, { config, side, index, offset }, controller.signal)
      .then(({ data }) => { if (!controller.signal.aborted) setResponse({ key, data }) })
      .catch(e => { if (!controller.signal.aborted) setResponse({ key, error: message(e) }) })
    return () => controller.abort()
  }, [api, id, config, side, index, offset, key])
  return response?.key === key ? response : {}
}
