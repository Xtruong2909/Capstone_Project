import { useEffect, useState } from 'react'
import { validationService } from '../services/validationService'
import { extractErrorMessage } from '../features/scientist/utils/formatters'

export function useValidationFinalTest(studyId) {
  const [study, setStudy] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    let timer
    async function load() {
      try {
        const next = await validationService.get(studyId)
        if (!active) return
        setStudy(next)
        if (next.status === 'FINALIZING') timer = setTimeout(load, 2000)
      } catch (err) {
        if (active) setError(extractErrorMessage(err, 'Không tải được thí nghiệm Test.'))
      }
    }
    load()
    return () => { active = false; clearTimeout(timer) }
  }, [studyId])

  async function runTest() {
    if (busy || study?.status !== 'SELECTED') return null
    setBusy(true)
    setError('')
    try {
      const result = await validationService.finalize(studyId)
      setStudy(result)
      return result
    } catch (err) {
      setError(extractErrorMessage(err, 'Không chạy được đánh giá Test.'))
      try { setStudy(await validationService.get(studyId)) } catch { /* Keep the original error. */ }
      return null
    } finally {
      setBusy(false)
    }
  }

  return { study, busy, error, runTest }
}
