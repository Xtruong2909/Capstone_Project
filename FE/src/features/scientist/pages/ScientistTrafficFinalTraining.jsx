import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTrafficFinalTraining } from '../../../hooks/useTrafficFinalTraining'
import { duration, number } from './TrafficLagSampleDetail'

const MODELS = { rf: 'Random Forest', xgb: 'XGBoost', lgbm: 'LightGBM' }
const SCALING = { none: 'Không chuẩn hóa', minmax: 'Min-Max Scaling', standard: 'Standard Scaling' }
const STATUS = { pending: 'Chưa huấn luyện', running: 'Đang huấn luyện', complete: 'Hoàn thành', failed: 'Thất bại', stopped: 'Đã dừng' }
const metric = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const fmt = value => value == null ? '—' : metric.format(value)
const label = row => `${MODELS[row.model]} · ${duration(row.resolution)} · Horizon ${duration(row.horizon)}`

function Table({ headings, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headings.map(heading => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

export default function ScientistTrafficFinalTraining({ datasetId, fileId, jobId, targetId, splitId, method }) {
  const [query] = useSearchParams()
  const [selection, setSelection] = useState([])
  const [validated, setValidated] = useState('')
  const runId = query.get('run_id')
  const configId = query.get('model_config')
  const { report, busy, error, run } = useTrafficFinalTraining(datasetId, fileId, jobId, targetId, splitId, method, configId, runId)
  const go = (stage, extra = {}) => `?${new URLSearchParams({ ...Object.fromEntries(query), ...extra, stage })}`
  const running = report?.status === 'running'
  const selectable = report?.groups.filter(row => row.best && row.status !== 'complete') ?? []
  const chosen = selectable.filter(row => selection.includes(row.id)).map(row => row.id)
  const all = selectable.length > 0 && chosen.length === selectable.length
  const canSave = report?.groups.some(row => row.result) || Object.values(report?.baselines ?? {}).some(row => row.path)
  const current = report?.groups.find(row => row.id === report.current)
  const progress = report?.total ? 100 * report.processed / report.total : 0
  const signature = chosen.join(',')

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={go('tuning')}>Quay lại hiệu chỉnh siêu tham số</Link>
    {!configId || !runId ? <p role="status">Hãy lưu kết quả hiệu chỉnh trước khi huấn luyện mô hình cuối.</p> : null}
    {!report && !error && configId && runId && <p role="status">Đang tải dữ liệu Final Train…</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {report && <>
      <h2>Cấu hình huấn luyện</h2>
      <p>{report.config.dataset_label ?? 'pNEUMA'} ? · {report.config.dataset_id} · Fixed Input Steps ({report.config.input_steps} bước) · Target Window {duration(report.config.window)} · {SCALING[report.method]}</p>
      <p><strong>Ngày Final Train:</strong> {report.dates.join(', ')}. Không dùng dữ liệu Test để huấn luyện.</p>
      <div className="validation-actions">
        <button type="button" className="btn-secondary" disabled={running || busy || !selectable.length}
          onClick={() => setSelection(all ? [] : selectable.map(row => row.id))}>{all ? 'Bỏ chọn tất cả' : 'Chọn tất cả'}</button>
      </div>
      <Table headings={['Chọn', 'Mô hình', 'Input Resolution', 'Horizon', 'Input History', 'Mẫu Train', 'Đặc trưng', 'Thời gian fit (s)', 'Trạng thái']}>
        {report.groups.map(row => <tr key={row.id}>
          <td><input type="checkbox" aria-label={label(row)} checked={chosen.includes(row.id)}
            disabled={!row.best || Boolean(row.result) || busy || running}
            onChange={event => setSelection(previous => event.target.checked ? [...previous, row.id] : previous.filter(id => id !== row.id))} /></td>
          <td><details><summary>{MODELS[row.model]}</summary>
            {!row.best ? <p>Chưa có bộ tốt nhất cho nhóm này. Quay lại bước hiệu chỉnh.</p> : <>
              <p><strong>{row.best.id}</strong> · MAE Validation {fmt(row.best.mae_mean)} · RMSE Validation {fmt(row.best.rmse_mean)} xe/phút</p>
              <p>{Object.entries(row.best.parameters).map(([name, value]) => `${name}=${value ?? 'None'}`).join(', ')}</p>
            </>}
            <p>Thứ tự đặc trưng: {report.features.join(', ')}</p>
            {row.result && <p>Đường dẫn mô hình: <code>{row.result.path}</code></p>}
            {row.error && <p role="alert">{row.error}</p>}
          </details></td>
          <td>{duration(row.resolution)}</td><td>{duration(row.horizon)}</td><td>{duration(row.history)}</td>
          <td>{number.format(row.samples)}</td><td>{number.format(report.features.length)}</td>
          <td>{fmt(row.result?.training_time)}</td><td>{row.best ? STATUS[row.status] : 'Thiếu kết quả hiệu chỉnh'}</td>
        </tr>)}
      </Table>
      <div className="sci-temporal-config__actions">
        <button type="button" className="btn-secondary" disabled={!chosen.length || busy || running}
          onClick={async () => { if (await run('validate', chosen)) setValidated(signature) }}>Kiểm tra cấu hình</button>
        <button type="button" className="sci-training-button" disabled={!signature || signature !== validated || running || busy}
          onClick={() => run('start', chosen)}>Bắt đầu huấn luyện</button>
        <button type="button" className="btn-secondary" disabled={!running || busy || report.stop_requested}
          onClick={() => run('stop')}>{running && report.stop_requested ? 'Đang dừng…' : 'Dừng'}</button>
        <button type="button" className="btn-secondary" disabled={busy || report.status !== 'stopped'} onClick={() => run('resume')}>Tiếp tục</button>
      </div>
      {signature && signature === validated && !running && <p role="status">Cấu hình đã kiểm tra hợp lệ cho {chosen.length} nhóm đã chọn.</p>}
      {report.total > 0 && <>
        <h3>Tiến trình</h3>
        <p role="status">{STATUS[report.status]} · {report.completed}/{report.total} mô hình hoàn thành · {fmt(progress)}% đã xử lý · {fmt(report.elapsed)} giây</p>
        {current && <p>{label(current)}</p>}
        {running && <progress max={report.total} value={report.processed} aria-label="Tiến độ huấn luyện cuối" />}
      </>}
      {Object.keys(report.baselines).length > 0 && <>
        <h3>Baseline đã chọn</h3>
        <Table headings={['Baseline', 'Phương pháp', 'Trạng thái', 'Thao tác']}>
          {report.baselines.ha && <tr><td>Historical Average</td><td>Trung bình theo giờ cửa sổ trên Final Train</td>
            <td>{report.baselines.ha.path ? 'Hoàn thành' : 'Chưa xây dựng'}</td>
            <td><button type="button" className="btn-secondary" disabled={running || busy || Boolean(report.baselines.ha.path)}
              onClick={() => run('ha')}>Xây dựng Historical Average</button></td></tr>}
          {report.baselines.per && <tr><td>Persistence</td><td>Sự kiện qua đường đếm trong 1 phút gần nhất</td>
            <td>{report.baselines.per.path ? 'Sẵn sàng dự báo' : 'Chưa sẵn sàng'}</td>
            <td><button type="button" className="btn-secondary" disabled={running || busy || Boolean(report.baselines.per.path)}
              onClick={() => run('per')}>Kiểm tra Persistence</button></td></tr>}
        </Table>
      </>}
      <div className="sci-temporal-config__actions">
        <button type="button" className="btn-secondary" disabled={!canSave || running || busy || report.status === 'stopped' || report.saved}
          onClick={() => run('save')}>{report.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
        {report.saved && <Link className="sci-training-button" to={go('test-prediction', { final_id: report.snapshot_id })}>Dự báo trên tập Test</Link>}
      </div>
    </>}
  </div></section>
}
