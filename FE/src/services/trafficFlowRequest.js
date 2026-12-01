// Preview/calculation endpoints are read-only, so one transient retry is safe.
export function trafficFlowErrorMessage(error) {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail)) return detail.map((item) => item.msg).filter(Boolean).join('; ')
  if (['ECONNABORTED', 'ETIMEDOUT'].includes(error?.code)) {
    return 'Hết thời gian chờ máy chủ tính Traffic Flow. Hãy thử lại phiên này.'
  }
  const status = error?.response?.status
  if (status) return `Máy chủ trả lỗi HTTP ${status} khi xử lý Traffic Flow. Hãy thử lại phiên này.`
  return 'Kết nối tới máy chủ bị gián đoạn khi xử lý Traffic Flow. Hãy thử lại phiên này.'
}

function isTransient(error) {
  if (error?.code === 'ERR_CANCELED' || error?.name === 'AbortError') return false
  const status = error?.response?.status
  return status ? [408, 429, 502, 503, 504].includes(status)
    : ['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT'].includes(error?.code)
}

export async function requestTrafficFlow(operation, signal, retryDelay = 800) {
  try {
    return await operation()
  } catch (error) {
    if (signal?.aborted || !isTransient(error)) throw error
    await new Promise((resolve, reject) => {
      const cancel = () => {
        clearTimeout(timer)
        reject(new DOMException('Request aborted', 'AbortError'))
      }
      const timer = setTimeout(() => {
        signal?.removeEventListener('abort', cancel)
        resolve()
      }, retryDelay)
      signal?.addEventListener('abort', cancel, { once: true })
      if (signal?.aborted) cancel()
    })
    return operation()
  }
}

