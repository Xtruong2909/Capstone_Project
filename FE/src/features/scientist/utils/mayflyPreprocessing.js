export function preprocessingAsset(filename) {
  return `${import.meta.env.BASE_URL}mayfly-preprocessing/${filename}`
}

export async function loadPreprocessingResult(signal) {
  const response = await fetch(preprocessingAsset('summary.json'), { signal, cache: 'no-cache' })
  if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('Chưa có kết quả tiền xử lý để hiển thị.')
  }
  return response.json()
}
