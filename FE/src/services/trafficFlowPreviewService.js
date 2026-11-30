import apiClient from './apiClient'
import { requestTrafficFlow } from './trafficFlowRequest'

const flowPath = (groupId) => groupId ? `/ds/traffic-flow/groups/${groupId}` : '/local/traffic-flow'

export async function getTrafficFlowPreview(sessionId, signal, groupId) {
  const { data } = await requestTrafficFlow(() => apiClient.get(flowPath(groupId), {
    params: sessionId ? { session_id: sessionId } : {}, signal, timeout: 120000,
  }), signal)
  return data
}

export async function calculateTrafficFlowPreview(sessionId, line, signal, groupId) {
  const { data } = await requestTrafficFlow(() => apiClient.post(`${flowPath(groupId)}/calculate`, {
    session_id: sessionId, line,
  }, { signal, timeout: 120000 }), signal)
  return data
}

export async function getTrafficFlowAudit(sessionId, line, minute, signal, groupId) {
  const { data } = await apiClient.post(`${flowPath(groupId)}/audit`, {
    session_id: sessionId, line, minute,
  }, { signal, timeout: 120000 })
  return data
}

export function downloadTrafficFlowAudit(packet) {
  const blob = new Blob([JSON.stringify(packet, null, 2)], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `flow-audit-${packet.audit.session.filename.replace(/\.[^.]+$/, '')}-${packet.audit.minute.timestamp.slice(11, 16).replace(':', '')}.json`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
