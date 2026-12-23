import { Clock3, RefreshCw, ChevronDown } from 'lucide-react'
import { useAdminForecastOrigins } from '../../../hooks/useAdminForecastOrigins'
import { formatDatasetDateTime, formatTimezoneLabel } from '../../scientist/utils/formatters'
import AdminForecastOriginResults from '../components/AdminForecastOriginResults'
import '../ExperimentStatistics.css'
import '../ForecastOrigins.css'

function OriginFilter({ title, value, onChange, disabled, children }) {
  return <label className="exp-stat-filter"><span>{title}</span><span className="exp-stat-select">
    <select value={value} onChange={event => onChange(event.target.value)} disabled={disabled}>{children}</select>
    <ChevronDown size={15} aria-hidden="true" />
  </span></label>
}

export default function AdminForecastOriginsPage() {
  const state = useAdminForecastOrigins()
  const { catalog, analysis, groups, experiments, groupId, experimentId } = state
  const data = analysis.data
  const busy = catalog.loading || catalog.refreshing || analysis.loading || analysis.refreshing
  const error = catalog.error || analysis.error
  const sessions = data?.sessions || []
  const activeTimeZone = data?.timezone || data?.timestamp_timezone || 'Europe/Athens'
  const tzLabel = formatTimezoneLabel(activeTimeZone)
  return <div className="adm-page exp-stat-page origin-page">
    <section className="exp-stat-hero">
      <div className="exp-stat-heading"><div className="adm-panel__icon adm-tone--blue"><Clock3 size={24} /></div>
        <div><p className="exp-stat-eyebrow">TRAFFIC FLOW · TRAIN / TEST</p><h2>Phân tích theo thời gian</h2>
          <p>Dự báo Random Forest theo từng batch, phiên ghi hình và thời gian gốc thuộc tập Test.</p></div>
      </div>
      <button type="button" className="adm-btn adm-btn--primary" disabled={busy} onClick={state.reload}>
        <RefreshCw size={16} />Làm mới
      </button>
    </section>
    <section className="adm-panel exp-stat-filters" aria-label="Chọn phạm vi phân tích thời gian">
      <div className="exp-stat-filter-head"><h3>Phạm vi phân tích</h3><span className="exp-stat-test">TEST</span></div>
      <div className="exp-stat-filter-grid">
        <OriginFilter title="Batch" value={groupId} onChange={state.selectGroup} disabled={!groups.length}>
          {!groups.length && <option value="">Chưa có batch có kết quả</option>}
          {groups.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
        </OriginFilter>
        <OriginFilter title="Thí nghiệm Train/Test" value={experimentId} onChange={state.selectExperiment} disabled={!experiments.length}>
          {!experiments.length && <option value="">Chưa có thí nghiệm</option>}
          {experiments.map((row, index) => <option key={row.experiment_id} value={row.experiment_id}>
            {row.experiment_name} · {new Date(row.created_at).toLocaleDateString('vi-VN')}{index === 0 ? ' · Mới nhất' : ''}
          </option>)}
        </OriginFilter>
        <OriginFilter title="Phiên ghi hình" value={data?.selected_session_id || ''} onChange={state.selectSession} disabled={!sessions.length || analysis.loading}>
          {!sessions.length && <option value="">Chưa có phiên Test hợp lệ</option>}
          {sessions.map(row => <option key={row.session_id} value={row.session_id}>{row.filename}</option>)}
        </OriginFilter>
        <OriginFilter title={`Thời gian gốc (${tzLabel})`} value={data?.selected_origin_time || ''} onChange={state.selectOrigin} disabled={!data?.origins?.length || analysis.loading}>
          {!data?.origins?.length && <option value="">Chưa có thời gian gốc</option>}
          {(data?.origins || []).map(time => <option key={time} value={time}>{formatDatasetDateTime(time, activeTimeZone)}</option>)}
        </OriginFilter>
      </div>
    </section>
    {error && <div className="exp-stat-error" role="alert">{error}
      <button type="button" className="adm-btn adm-btn--ghost" disabled={busy} onClick={state.reload}>Thử lại</button>
    </div>}
    {busy && <div className="adm-panel exp-stat-empty" role="status">Đang tải phân tích dự báo…</div>}
    {!busy && !error && !experiments.length && <div className="adm-panel exp-stat-empty">Chưa có thí nghiệm Traffic Flow Train/Test đã hoàn thành.</div>}
    {!analysis.loading && data && !error && <AdminForecastOriginResults data={data} />}
  </div>
}
