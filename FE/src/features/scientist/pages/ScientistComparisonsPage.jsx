import { Link } from 'react-router-dom'
import { ChevronRight, GitCompareArrows } from 'lucide-react'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { useScienceExperiments } from '../../../hooks/useScienceWorkflow'
import { useMayflyEvaluationHistory } from '../../../hooks/useMayflyEvaluationHistory'
import { isTrainTestExperiment } from '../utils/experimentPreset'

export default function ScientistComparisonsPage() {
  const { groups, isLoading: groupsLoading, error: groupsError } = useApprovedGroups()
  const { experiments, loading, error } = useScienceExperiments()
  const mayfly = useMayflyEvaluationHistory(groups, undefined, true)
  const counts = new Map()
  for (const experiment of experiments) {
    if (experiment.status === 'COMPLETED' && isTrainTestExperiment(experiment)) {
      counts.set(experiment.group_id, (counts.get(experiment.group_id) ?? 0) + 1)
    }
  }
  const comparableGroups = groups.filter(({ group_id: id }) => counts.has(id))
  const groupNames = new Map(groups.map(group => [group.group_id, group.group_name]))
  const waiting = groupsLoading || loading || mayfly.loading
  const formatter = new Intl.DateTimeFormat('vi-VN', { dateStyle: 'short', timeStyle: 'short' })

  return <div className="sci-page sci-comparison-page">
    <header className="sci-comparison-hero">
      <div className="sci-comparison-hero__icon"><GitCompareArrows size={28} aria-hidden="true" /></div>
      <div className="sci-comparison-hero__content">
        <h1>So sánh</h1>
        <p>Chọn một batch để so sánh thí nghiệm trên cùng tập Test, hoặc mở kết quả đánh giá MnDOT Mayfly.</p>
      </div>
    </header>
    {waiting && <div className="sci-state" role="status">Đang tải kết quả…</div>}
    {[groupsError, error, mayfly.error].filter(Boolean).map((message, index) =>
      <div className="sci-state sci-state--error" role="alert" key={index}>{message}</div>)}
    {!waiting && !groupsError && !error && !mayfly.error && !comparableGroups.length && !mayfly.items.length &&
      <div className="sci-state">Chưa có thí nghiệm hoàn thành để so sánh. <Link to="/scientist/experiments">Xem thí nghiệm</Link></div>}
    {comparableGroups.length > 0 && <section aria-label="So sánh theo batch" className="sci-overview-list">
      {comparableGroups.map(group => <Link key={group.group_id} className="sci-overview-row"
        to={`/scientist/experiments/groups/${group.group_id}/compare`}>
        <span className="sci-overview-row__info">
          <strong>{group.group_name}</strong>
          <span className="sci-overview-row__meta">{counts.get(group.group_id)} thí nghiệm hoàn thành</span>
        </span>
        <span className="sci-action-chip sci-action-chip--primary">So sánh thí nghiệm <ChevronRight size={15} /></span>
      </Link>)}
    </section>}
    {mayfly.items.length > 0 && <section className="admin-card">
      <div className="admin-card__header"><h2 className="admin-card__title">Đánh giá MnDOT Mayfly</h2></div>
      <div className="sci-overview-list">
        {mayfly.items.map(item => <Link key={item.id} className="sci-overview-row"
          to={`/scientist/datasets/groups/${item.groupId}/mayfly-evaluation-workflow?${new URLSearchParams({
            experiment: item.anchor, stage: 'evaluation', evaluation: item.id,
          })}`}>
          <span className="sci-overview-row__info">
            <strong>{groupNames.get(item.groupId)} · Detector {item.detector}</strong>
            <span className="sci-overview-row__meta">{formatter.format(new Date(item.completed_at))} · {item.models.join(', ')}</span>
          </span>
          <span className="sci-action-chip sci-action-chip--primary">Xem kết quả <ChevronRight size={15} /></span>
        </Link>)}
      </div>
    </section>}
  </div>
}
