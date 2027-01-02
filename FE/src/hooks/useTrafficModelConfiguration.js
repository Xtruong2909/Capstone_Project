import { useEffect, useState } from 'react'
import { requestTrafficModelConfiguration } from '../services/featureEdaService'

const formatDefault = (name, value) => name === 'max_features' && value === 1 ? '1.0' : value == null ? 'None' : String(value)
const DEFAULT_SEARCH = { search_method: 'grid', early_stopping: false }
const message = failure => {
  const detail = failure.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Không thể kiểm tra cấu hình mô hình.'
}

export function useTrafficModelConfiguration(datasetId, fileId, jobId, targetId, splitId, method) {
  const [source, setSource] = useState(null)
  const [forms, setForms] = useState({})
  const [models, setModels] = useState([])
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(Boolean(targetId && splitId))
  const [error, setError] = useState('')

  useEffect(() => {
    if (!targetId || !splitId) return
    const request = new AbortController()
    requestTrafficModelConfiguration(datasetId, fileId, jobId, targetId, splitId, method, null, null, request.signal)
      .then(value => {
        if (request.signal.aborted) return
        setSource(value)
        setForms(Object.fromEntries(Object.entries(value.parameters).map(([model, fields]) => [
          model, Object.fromEntries(Object.entries(fields).map(([name, field]) => [
            name, formatDefault(name, field.values[0]),
          ])),
        ])))
      }).catch(failure => { if (!request.signal.aborted) setError(message(failure)) })
      .finally(() => { if (!request.signal.aborted) setBusy(false) })
    return () => request.abort()
  }, [datasetId, fileId, jobId, targetId, splitId, method])

  function edit(setter, updater) {
    setter(updater)
    setResult(null)
    setError('')
  }

  const hasInvalidField = models.some(model => Object.values(forms[model] ?? {}).some(input =>
    input.split(',').some(value => !value.trim())))
  const valid = models.length > 0 && !hasInvalidField
  async function run(action) {
    setBusy(true)
    setError('')
    try {
      const parameters = Object.fromEntries(models.filter(model => forms[model]).map(model => [
        model, Object.fromEntries(Object.entries(forms[model]).map(([name, input]) => [name, input.split(',').map(value => value.trim())])),
      ]))
      setResult(await requestTrafficModelConfiguration(datasetId, fileId, jobId, targetId, splitId, method, action, {
        ...DEFAULT_SEARCH, models, parameters,
      }))
    } catch (failure) {
      setResult(null)
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }

  return { source, result, busy, error, valid, hasInvalidField, models, forms, run,
    toggle: model => edit(setModels, previous => previous.includes(model) ? previous.filter(value => value !== model) : [...previous, model]),
    changeParameter: (model, name, value) => edit(setForms, previous => ({ ...previous, [model]: { ...previous[model], [name]: value } })),
  }
}
