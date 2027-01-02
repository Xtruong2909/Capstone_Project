import { Link, useLocation, useSearchParams } from 'react-router-dom'
import '../pages/ScientistTrafficTemporalPage.css'

const STEPS = [
  ['temporal', 'Tổng hợp thời gian'],
  ['input', 'Đặc trưng đầu vào'],
  ['target', 'Xây dựng Target', 'input_steps'],
  ['sync', 'Đồng bộ mẫu', 'target'],
  ['split', 'Chia dữ liệu', 'target'],
  ['preprocess', 'Tiền xử lý', 'split_id'],
  ['model', 'Cấu hình mô hình', 'method'],
  ['tuning', 'Hiệu chỉnh siêu tham số', 'model_config'],
  ['final-training', 'Huấn luyện cuối', 'run_id'],
  ['test-prediction', 'Dự báo Test', 'final_id'],
  ['model-evaluation', 'Đánh giá', 'final_id'],
  ['research-comparison', 'So sánh nghiên cứu', 'final_id'],
]

export function trafficWorkflowPath(base, query, step) {
  const destination = new URLSearchParams(query)
  const targetPage = step !== 'temporal' && step !== 'input'
  if (targetPage && step !== 'target') destination.set('stage', step)
  else destination.delete('stage')
  const path = targetPage ? `${base}/input-features/target` : step === 'input' ? `${base}/input-features` : base
  return destination.size ? `${path}?${destination}` : path
}

export default function TrafficWorkflowNav({ base, active, inputSaved = false }) {
  const [query] = useSearchParams()
  const { state } = useLocation()
  const current = STEPS.findIndex(([step]) => step === active)
  return <nav aria-label="Các bước thực nghiệm lưu lượng" className="sci-traffic-workflow">
    {STEPS.map(([step, label, required], index) => {
      const enabled = index <= current || (!required || query.has(required)
        && (step !== 'target' || inputSaved || query.has('target')))
      const className = step === active ? 'sci-training-button' : 'sci-action-chip'
      return enabled
        ? <Link key={step} state={state} aria-current={step === active ? 'step' : undefined} className={className}
          to={trafficWorkflowPath(base, query, step)}>{label}</Link>
        : <button key={step} type="button" className={className} disabled title="Cần lưu kết quả ở bước trước">{label}</button>
    })}
  </nav>
}
