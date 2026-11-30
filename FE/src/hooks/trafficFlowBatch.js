export function prepareFlowBatch(sessions, previous, retryFailed) {
  const saved = new Map(previous.map((entry) => [entry.session.id, entry]))
  return sessions.map((session) => {
    const entry = saved.get(session.id)
    if (retryFailed && entry && entry.status !== 'error') return { ...entry }
    return { session, status: 'pending' }
  })
}
