import { useEffect, useState } from 'react'
import { getScientistSession } from '../services/scientistSession'

export function useMayflyArtifact(namespace, filename, read) {
  const cache = getScientistSession().mayfly
  const key = `artifact:${namespace}:${filename}`
  const [attempt, setAttempt] = useState(0)
  const [response, setResponse] = useState(null)
  useEffect(() => {
    if (!filename) return
    const controller = new AbortController()
    read(filename, controller.signal).then(data => {
      if (controller.signal.aborted) return
      cache.set(key, data)
      if (cache.size > 100) cache.delete(cache.keys().next().value)
      setResponse({ key, attempt, data })
    }).catch(error => {
      if (!controller.signal.aborted) setResponse({ key, attempt, error: error.message })
    })
    return () => controller.abort()
  }, [attempt, cache, filename, key, read])
  const active = filename && response?.key === key && response.attempt === attempt ? response : null
  const cached = filename ? cache.get(key) : undefined
  return {
    data: active?.data ?? cached,
    error: cached === undefined ? active?.error : undefined,
    retry: () => setAttempt(count => count + 1),
  }
}
