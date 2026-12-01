import { useMemo } from 'react'
import { predictionSessionMetrics } from '../features/scientist/utils/predictionSessionMetrics'

export function usePredictionSessionMetrics(predictions) {
  return useMemo(() => predictionSessionMetrics(predictions), [predictions])
}
