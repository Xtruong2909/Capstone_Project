import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTrafficTuning } from '../../../hooks/useTrafficTuning'
import { duration } from './TrafficLagSampleDetail'

const MODELS = { rf: 'Random Forest', xgb: 'XGBoost', lgbm: 'LightGBM' }
const STATUS = { pending: 'Chưa chạy', running: 'Đang chạy', complete: 'Hoàn thành', failed: 'Thất bại', stopped: 'Đã dừng' }
const format = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const fmt = value => value == null ? '—' : format.format(value)
const params = object => Object.entries(object).map(([name, value]) => `${name}=${value ?? 'None'}`).join(', ')
const label = row => `${MODELS[row.model]} · ${duration(row.resolution)} · Horizon ${duration(row.horizon)}`

function Table({ headings, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headings.map(heading => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

export default function ScientistTrafficTuning({ datasetId, fileId, jobId, targetId, splitId, method }) {
  const [query, setQuery] = useSearchParams()
  const runId = query.get('run_id')
  const configId = query.get('model_config')
  const [selection, setSelection] = useState([])
  const [group, setGroup] = useState('')
  const [view, setView] = useState(false)
  const { source, report, preview, busy, error, run } =
    useTrafficTuning(datasetId, fileId, jobId, targetId, splitId, method, configId, runId, view ? group : '')
  const available = source?.groups ?? []
  const selectable = available.filter(row => row.candidates > 0)
  const selected = available.filter(row => selection.includes(row.id))
  const allSelected = selectable.length > 0 && selectable.every(row => selection.includes(row.id))
  const current = available.find(row => row.id === report?.current?.group)
  const activeGroup = available.find(row => row.id === group)
  const rows = report?.overview ?? available
  const details = runId ? report?.detail_group === group && report.details?.length ? report.details : preview : preview
  const best = report?.overview.find(row => row.id === group)?.best
  const running = report?.status === 'running'
  const totalFolds = source?.folds.length ?? 0
  const planned = selected.reduce((sum, row) => sum + row.candidates * totalFolds, 0)
  const share = report?.total ? 100 * report.completed / report.total : 0
  const go = stage => `?${new URLSearchParams({ ...Object.fromEntries(query), stage })}`

  function openRun(id) {
    const next = new URLSearchParams(query)
    if (id) next.set('run_id', id)
    else next.delete('run_id')
    setQuery(next)
  }

  async function start() {
    const result = await run('start', selection)
    if (result) openRun(result.id)
  }

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={go('model')}>Quay lại cấu hình mô hình</Link>
    {!configId && <p role="status">Hãy lưu cấu hình mô hình trước khi hiệu chỉnh.</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {source && <>
      <h2>Nhóm hiệu chỉnh</h2>
      <p>{source.config.dataset_label ?? 'pNEUMA'} ? · {source.config.dataset_id} · {source.config.input_steps} Input Steps · Target Window {duration(source.config.window)} · {totalFolds} Fold Validation</p>
      <p>Duyệt toàn bộ tổ hợp hợp lệ. Không dùng Early Stopping, Final Train hoặc Test.</p>
      <div className="validation-actions">
        <button type="button" className="btn-secondary" disabled={busy || running || !selectable.length}
          onClick={() => setSelection(allSelected ? [] : selectable.map(row => row.id))}>
          {allSelected ? 'Bỏ chọn tất cả' : 'Chọn tất cả'}
        </button>
      </div>
      <Table headings={['Chọn', 'Mô hình', 'Input Resolution', 'Input History', 'Forecast Horizon', 'Tổ hợp']}>
        {available.map(row => <tr key={row.id}>
          <td><input type="checkbox" aria-label={label(row)} checked={selection.includes(row.id)} disabled={busy || running || !row.candidates}
            onChange={event => setSelection(previous => event.target.checked ? [...previous, row.id] : previous.filter(id => id !== row.id))} /></td>
          <td>{MODELS[row.model]}</td><td>{duration(row.resolution)}</td><td>{duration(row.history)}</td>
          <td>{duration(row.horizon)}</td><td>{fmt(row.candidates)}</td>
        </tr>)}
      </Table>
      <p>{selected.length}/{available.length} nhóm được chọn · {fmt(planned)} lượt fit dự kiến.</p>
      <div className="sci-temporal-config__actions">
        <button type="button" className="sci-training-button" disabled={!planned || busy || running || Boolean(runId && !report)}
          onClick={start}>Bắt đầu hiệu chỉnh</button>
        <button type="button" className="btn-secondary" disabled={!running || busy || report.stop_requested} onClick={() => run('stop')}>
          {report?.stop_requested && running ? 'Đang dừng…' : 'Dừng'}</button>
        <button type="button" className="btn-secondary" disabled={busy || !['stopped', 'failed', 'pending'].includes(report?.status)}
          onClick={() => run('resume')}>Tiếp tục</button>
        <button type="button" className="btn-secondary" disabled={busy || report?.status !== 'complete' || report.saved}
          onClick={() => run('save')}>{report?.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
      </div>
      {(source.runs.length > 0 || runId) && <label>Lượt hiệu chỉnh <select className="sci-dataset-select" value={runId ?? ''}
        onChange={event => openRun(event.target.value)}>
        <option value="">Chưa chọn</option>
        {[...new Set([...(runId ? [runId] : []), ...source.runs])].map(id => <option value={id} key={id}>{id}</option>)}
      </select></label>}
      {report && <>
        <h3>Tiến trình</h3>
        <p role="status">{STATUS[report.status]} · {fmt(report.completed)}/{fmt(report.total)} lượt đã xử lý ({fmt(share)}%) · {fmt(report.elapsed)} giây</p>
        {current && <p>{label(current)} · C{report.current.candidate} · {report.current.fold}</p>}
        {running && <progress max={report.total} value={report.completed} aria-label="Tiến độ hiệu chỉnh" />}
        {report.error && <p role="alert">{report.error}</p>}
      </>}

      <h3>Tổng hợp kết quả</h3>
      <Table headings={['Mô hình', 'Input Resolution', 'Forecast Horizon', 'Đã thử', 'Tổ hợp tốt nhất', 'MAE Mean', 'RMSE Mean', 'Trạng thái']}>
        {rows.map(row => <tr key={row.id}><td>{MODELS[row.model]}</td><td>{duration(row.resolution)}</td>
          <td>{duration(row.horizon)}</td><td>{fmt(row.attempted ?? 0)}</td><td>{row.best?.id ?? '—'}</td>
          <td>{fmt(row.best?.mae_mean)}</td><td>{fmt(row.best?.rmse_mean)}</td><td>{STATUS[row.status ?? 'pending']}</td></tr>)}
      </Table>
      <div className="sci-fixed-filter">
        <label className="sci-fixed-filter__field">Nhóm xem chi tiết <select className="sci-dataset-select" value={group}
          onChange={event => { setGroup(event.target.value); setView(false) }}>
          <option value="">Chọn nhóm</option>
          {available.map(row => <option key={row.id} value={row.id}>{label(row)}</option>)}
        </select></label>
        <button type="button" className="btn-secondary" disabled={!group} onClick={() => setView(true)}>Xem tổ hợp siêu tham số</button>
      </div>
      {view && activeGroup && <>
        {best && <p><strong>Tốt nhất: {best.id}</strong> · {label(activeGroup)} · {source.config.input_steps} Input Steps ·
          Lịch sử {duration(activeGroup.history)} · MAE {fmt(best.mae_mean)} · RMSE {fmt(best.rmse_mean)} ± {fmt(best.rmse_std)} xe/phút
          <br />{params(best.parameters)}</p>}
        {details?.length ? <Table headings={['STT', 'Configuration ID', 'Siêu tham số', 'Số Fold', 'MAE Mean', 'RMSE Mean', 'RMSE Std', 'Fit TB (s)', 'Xếp hạng', 'Trạng thái']}>
          {details.map((row, index) => <tr key={row.id}>
            <td>{index + 1}</td><td>{row.id}{row.rank === 1 ? ' · Tốt nhất' : ''}</td>
            <td><details><summary>Tham số và kết quả Fold</summary><p>{params(row.parameters)}</p>
              {row.folds.length > 0 && <Table headings={['Fold', 'Mẫu Train', 'Mẫu Validation', 'MAE', 'RMSE', 'Fit (s)', 'Dự báo (s)']}>
                {row.folds.map(item => <tr key={item.name}><th scope="row">{item.name}</th>
                  {item.error ? <td colSpan={6}>{item.error}</td> : <>
                    <td>{fmt(item.train_samples)}</td><td>{fmt(item.validation_samples)}</td>
                    <td>{fmt(item.mae)}</td><td>{fmt(item.rmse)}</td><td>{fmt(item.training)}</td><td>{fmt(item.prediction)}</td>
                  </>}</tr>)}
              </Table>}
            </details></td>
            <td>{row.folds.length}/{totalFolds}</td><td>{fmt(row.mae_mean)}</td><td>{fmt(row.rmse_mean)}</td><td>{fmt(row.rmse_std)}</td>
            <td>{fmt(row.training_mean)}</td><td>{fmt(row.rank)}</td><td>{STATUS[row.status]}</td>
          </tr>)}
        </Table> : <p>Chưa có kết quả cho nhóm này trong lượt đang xem.</p>}
      </>}
      {report?.saved && report.overview.some(row => row.best) &&
        <div><Link className="sci-training-button" to={go('final-training')}>Huấn luyện mô hình cuối cùng</Link></div>}
    </>}
  </div></section>
}
