import { useState } from 'react'
import { extractErrorMessage } from '../features/scientist/utils/formatters'

export function useEdaTrainingSplit(api, jobId, previousSplit) {
  const [train, setTrain] = useState(previousSplit?.train ?? 50)
  const [validation, setValidation] = useState(previousSplit?.validation ?? 25)
  const [split, setSplit] = useState(previousSplit ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const test = 100 - train - validation

  const prepare = async (event) => {
    event.preventDefault()
    if (busy || train <= 0 || validation <= 0 || test <= 0) return
    setBusy(true)
    setError('')
    setSplit(null)
    try {
      const response = await api.trainingSplit(jobId, train, validation)
      setSplit({ ...response, train, validation })
    } catch (err) {
      setError(extractErrorMessage(err, 'Không chia được dữ liệu.'))
    } finally {
      setBusy(false)
    }
  }

  return { train, validation, test, setTrain, setValidation, split, busy, error, prepare }
}
