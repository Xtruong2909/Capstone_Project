import { NavLink, useParams, useSearchParams } from 'react-router-dom'
import { STAGES } from '../utils/mayflyExperimentSettings'
import '../pages/MayflyTemporalAggregationPage.css'

const steps = [
  ['preprocessing', 'Tiền xử lý'],
  ['mayfly-temporal-aggregation', 'Tổng hợp thời gian'],
  ['mayfly-spatiotemporal-features', 'Xây dựng đặc trưng'],
  ['mayfly-target-construction', 'Xây dựng Target'],
  ['mayfly-train-test', 'Chia Train/Test'],
  ['mayfly-normalization', 'Chuẩn hóa'],
  ['mayfly-forest', 'Random Forest'],
]

export default function MayflyWorkflowNav({ children, experimentId }) {
  const { groupId } = useParams()
  const [params] = useSearchParams()
  const query = params.toString()
  return <nav className="mayfly-temporal__pagination mayfly-workflow-nav" aria-label="Các bước thực nghiệm Mayfly">
    {steps.map(([path, label]) => <NavLink
      key={path} end
      to={`/scientist/datasets/groups/${groupId}/${path}${query ? '?' + query : ''}`}
      className={({ isActive }) => isActive ? 'sci-training-button' : 'sci-action-chip'}
    >{label}</NavLink>)}
    {children ?? STAGES.map(([stage, label]) => {
      const anchor = experimentId ?? params.get('experiment')
      if (!anchor) return <button key={stage} type="button" className="sci-action-chip" disabled
        title="Cần xác nhận kết quả Random Forest trước">{label}</button>
      const destination = new URLSearchParams(params)
      destination.set('experiment', anchor)
      destination.set('stage', stage)
      return <NavLink key={stage} className="sci-action-chip"
        to={`/scientist/datasets/groups/${groupId}/mayfly-evaluation-workflow?${destination}`}>{label}</NavLink>
    })}
  </nav>
}
