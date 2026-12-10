import { ChartColumn, RefreshCw, FilterX, Layers, FlaskConical, Files, SlidersHorizontal, ChevronDown } from 'lucide-react'
import { useAdminExperimentStatistics } from '../../../hooks/useAdminExperimentStatistics'
import { useLanguage } from '../../../hooks/useLanguage'
import AdminPageSkeleton from '../components/AdminPageSkeleton'
import ExperimentStatisticsTable from '../components/ExperimentStatisticsTable'
import '../ExperimentStatistics.css'

function Filter({ title, value, onChange, children }) {
  return <label className="exp-stat-filter"><span>{title}</span>
    <span className="exp-stat-select"><select value={value || ''} onChange={(event) => onChange(event.target.value)}>{children}</select><ChevronDown size={15} aria-hidden="true" /></span>
  </label>
}

export default function AdminExperimentStatisticsPage() {
  const state = useAdminExperimentStatistics()
  const { resource, data, filters, updateFilter } = state
  const research = state.source === 'research'
  const { language } = useLanguage()
  const label = (vi, en) => language === 'vi' ? vi : en
  const format = (value) => new Intl.NumberFormat(language === 'vi' ? 'vi-VN' : 'en-US', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(value)
  const busy = resource.loading || resource.refreshing
  if (resource.loading && !data) return <AdminPageSkeleton />
  return <div className="adm-page exp-stat-page">
    <section className="exp-stat-hero">
      <div className="exp-stat-heading"><div className="adm-panel__icon adm-tone--blue"><ChartColumn size={24} /></div>
        <div><p className="exp-stat-eyebrow">TRAFFIC FLOW · {research ? 'VALIDATION STUDY / FINAL TEST' : 'EXPLORATORY TRAIN / TEST'}</p><h2>{label('Thống kê thí nghiệm', 'Experiment statistics')}</h2>
          <p>{label('MAE và RMSE của ba mô hình tại +1, +3 và +5 phút.', 'MAE and RMSE for three models at +1, +3 and +5 minutes.')}</p></div>
      </div>
      <button type="button" className="adm-btn adm-btn--primary" disabled={busy} onClick={resource.reload}><RefreshCw size={16} className={busy ? 'animate-spin' : ''} />{label('Làm mới', 'Refresh')}</button>
    </section>
    <div className="exp-stat-source" role="group" aria-label={label('Nguồn kết quả', 'Result source')}>
      <button type="button" className="adm-btn" aria-pressed={research} onClick={() => state.changeSource('research')}>{label('Kết quả chính · Validation Study', 'Main results · Validation Study')}</button>
      <button type="button" className="adm-btn" aria-pressed={!research} onClick={() => state.changeSource('exploratory')}>{label('Khám phá · Train/Test', 'Exploration · Train/Test')}</button>
    </div>
    <aside className={`exp-stat-source-note${research ? '' : ' exp-stat-source-note--exploratory'}`}>
      <strong>{research ? label('Test cuối của các Validation Study được chỉ định', 'Final Test of designated Validation Studies') : label('Kết quả khám phá — không phải thống kê chính', 'Exploratory results — not the main research summary')}</strong>
      <p>{research ? label('Cấu hình được chọn bằng Validation, sau đó huấn luyện lại trên Train + Validation. Danh sách study cố định theo bảng Validation RP5; không tự chọn lại bằng điểm Test.', 'Configurations were selected on Validation and refitted on Train + Validation. Studies are fixed to the RP5 Validation table; final Test scores do not reselect them.') : label('Chế độ mặc định ở đây chọn run có Test RMSE trung bình thấp nhất mỗi batch. Vì Test tham gia chọn run, macro này chỉ dùng để khám phá.', 'The default here selects the lowest mean Test RMSE run per batch. Test participates in run selection, so this macro is exploratory only.')}</p>
      {research && <p>{label('Dữ liệu Test đã được xem trong các thí nghiệm trước: kết quả mang tính mô tả, chưa phải kiểm chứng độc lập trên dữ liệu mới. Thiếu kết quả được chỉ định sẽ báo lỗi, không thay bằng run khác.', 'Test data were inspected in earlier experiments: these results are descriptive, not independent confirmation on new data. Missing designated results produce an error, not a replacement run.')}</p>}
    </aside>
    {resource.error && <div className="exp-stat-error" role="alert">{resource.error} <button type="button" className="adm-btn adm-btn--ghost" onClick={resource.reload}>{label('Thử lại', 'Retry')}</button></div>}
    {busy && data && <p className="exp-stat-footnote" role="status">{label('Đang cập nhật kết quả theo bộ lọc…', 'Updating results for the selected filters…')}</p>}
    <div className="exp-stat-cards">
      {[{ icon: Layers, tone: 'blue', value: data?.batch_count ?? 0, title: label('Batch có kết quả', 'Batches with results') },
        { icon: FlaskConical, tone: 'purple', value: data?.experiment_count ?? 0, title: label('Thí nghiệm được chọn', 'Selected experiments') },
        { icon: Files, tone: 'green', value: data?.session_count ?? 0, title: label('Session trong tập Test', 'Test sessions') }].map(({ icon: Icon, tone, value, title }) =>
        <div className={`adm-panel exp-stat-card exp-stat-card--${tone}`} key={title}><span className="exp-stat-card-icon"><Icon size={22} /></span><div><span>{title}</span><strong>{value}</strong></div><span className="exp-stat-card-tag">{tone === 'purple' ? (research ? 'FINAL TEST' : 'TRAIN / TEST') : tone === 'green' ? 'TEST' : 'BATCH'}</span></div>)}
    </div>
    <section className="adm-panel exp-stat-filters" aria-label={label('Bộ lọc thống kê', 'Statistics filters')}>
      <div className="exp-stat-filter-head"><h3><SlidersHorizontal size={16} />{label('Phạm vi thống kê', 'Statistics filters')}</h3>
        <button type="button" className="exp-stat-reset" onClick={state.reset}><FilterX size={14} />{label('Đặt lại', 'Reset')}</button>
      </div>
      <div className="exp-stat-filter-grid">
        <Filter title="Batch" value={filters.group_id} onChange={(value) => updateFilter('group_id', value)}>
          <option value="">{label('Tất cả batch', 'All batches')}</option>{state.groups.map((group) => <option key={group.id} value={group.id}>{group.name}</option>)}
        </Filter>
        <Filter title={label('Thí nghiệm', 'Experiment')} value={filters.experiment_id} onChange={(value) => updateFilter('experiment_id', value)}>
          <option value="">{research ? label('Study được chỉ định mỗi batch', 'Designated study per batch') : label('Khám phá: Test thấp nhất mỗi batch', 'Exploration: lowest Test error per batch')}</option>{state.experiments.map((row) => <option key={row.experiment_id} value={row.experiment_id}>{row.group_name} · {research ? `Validation C${row.selected_candidate_index + 1} · ` : ''}{row.experiment_name} · {new Date(row.created_at).toLocaleDateString(language === 'vi' ? 'vi-VN' : 'en-US')}</option>)}
        </Filter>
        <Filter title={label('Mô hình', 'Model')} value={filters.model_type} onChange={(value) => updateFilter('model_type', value)}>
          <option value="">{label('Cả ba mô hình', 'All three models')}</option><option value="RANDOM_FOREST">Random Forest</option><option value="PERSISTENCE">Persistence</option><option value="HISTORICAL_AVERAGE">Historical Average</option>
        </Filter>
        <Filter title={label('Mốc dự báo', 'Horizon')} value={filters.horizon} onChange={(value) => updateFilter('horizon', value)}>
          <option value="">{label('Tất cả mốc', 'All horizons')}</option>{[1, 3, 5].map((value) => <option key={value} value={value}>+{value} {label('phút', 'min')}</option>)}
        </Filter>
      </div>
      <p className="exp-stat-filter-note"><span />{research ? label('Cả ba mô hình dùng cùng mẫu Test trong mỗi study. Bộ lọc chỉ đổi phạm vi hiển thị, không đổi study.', 'All three models use the same Test samples within each study. Filters change display scope, not the designated study.') : label('Kết quả Test của thí nghiệm Traffic Flow Train/Test đã hoàn thành.', 'Test results from completed manual Traffic Flow Train/Test experiments.')}</p>
      {!research && !filters.experiment_id && <p className="exp-stat-filter-note">{label('Mỗi batch chọn một thí nghiệm có RMSE trung bình Random Forest tại +1, +3, +5 phút thấp nhất; nếu bằng nhau xét MAE, sau đó thời gian mới nhất. Bộ lọc hiển thị không thay đổi thí nghiệm được chọn.', 'Each batch uses one experiment with the lowest mean Random Forest RMSE at +1, +3 and +5 minutes; ties use MAE, then the newest run. Display filters do not change this selection.')}</p>}
    </section>
    {data && <>
      <section className="adm-panel exp-stat-summary" aria-busy={busy}>
        <header className="exp-stat-section-head"><div><h3>{research ? label('Macro · Test cuối của Validation Study', 'Macro · Validation Study final Test') : label('Macro khám phá · Train/Test', 'Exploratory macro · Train/Test')}</h3>
          <p>{label('MAE/RMSE được tính riêng từng batch, sau đó lấy trung bình cộng giữa các batch đang chọn. Đơn vị: xe/phút.', 'MAE/RMSE are calculated within each batch, then averaged equally across selected batches. Unit: vehicles/minute.')}</p></div><span className="exp-stat-test">{research ? 'FINAL TEST' : 'EXPLORATORY'}</span></header>
        {data.summary.length ? <div className="exp-stat-summary-grid">{[1, 3, 5].map((horizon) => {
          const scores = data.summary.filter((row) => row.horizon === horizon)
          return scores.length > 0 && <div className="exp-stat-summary-card" key={horizon}>
            <div className="exp-stat-summary-card-head"><span className={`exp-stat-horizon exp-stat-horizon--${horizon}`}>+{horizon} {label('phút', 'min')}</span>
              <span>{scores[0].batch_count} batch · {scores[0].session_count} session</span></div>
            <ExperimentStatisticsTable rows={scores} scope="summary" compact label={label} format={format} />
          </div>
        })}</div>
          : <p className="exp-stat-empty">{label('Chưa có kết quả phù hợp bộ lọc.', 'No results match these filters.')}</p>}
      </section>
      {research && <details className="adm-panel exp-stat-provenance"><summary>{label('Nguồn kết quả · Study ID và thí nghiệm Test cuối', 'Provenance · Study IDs and final Test experiments')}</summary>
        <p>{label('Danh sách đối chiếu bảng Validation RP5, xác minh ngày 10/12/2026; điểm số được đọc từ API khi tải trang. Đây là danh sách hồi cứu, không phải đăng ký trước trên dữ liệu chưa xem.', 'Matched to the RP5 Validation table and verified on 10 December 2026; scores are read from the API on load. This is a retrospective cohort, not a preregistered unseen holdout.')}</p>
        <div className="exp-stat-table-wrap"><table className="exp-stat-table"><thead><tr><th>Batch</th><th>Study ID</th><th>{label('Thí nghiệm Test cuối', 'Final Test experiment')}</th></tr></thead><tbody>{data.selected_experiments.map((entry) => <tr key={entry.study_id}><td>{entry.group_name}</td><td>{entry.study_id}</td><td>{entry.experiment_id}</td></tr>)}</tbody></table></div>
      </details>}
      <p className="exp-stat-footnote">{label('MAE và RMSE càng thấp càng tốt. Màu xanh đánh dấu giá trị nhỏ nhất trong các mô hình đang hiển thị của cùng nhóm và mốc dự báo. Số mẫu tính riêng cho từng mô hình và mốc.', 'Lower MAE and RMSE are better. Green marks the lowest displayed score within the same group and horizon. Sample counts are per model and horizon.')}</p>
    </>}
  </div>
}
