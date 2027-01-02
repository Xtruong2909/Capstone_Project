import { useState } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import { ArrowRight, Clock3 } from 'lucide-react'
import { useTrafficTemporalAggregation } from '../../../hooks/useTrafficTemporalAggregation'
import ScientistBackLink from '../components/ScientistBackLink'
import TrafficWorkflowNav, { trafficWorkflowPath } from '../components/TrafficWorkflowNav'
import './ScientistTrafficTemporalPage.css'

const RESOLUTIONS = [[30, 'A1', '30 giây'], [60, 'A2', '1 phút'], [120, 'A3', '2 phút']]
const numbers = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 })
const formatTime = (value, timeZone = 'Europe/Athens') => {
  if (typeof value === 'string') return new Intl.DateTimeFormat('vi-VN', { timeZone, timeStyle: 'medium', hourCycle: 'h23' }).format(new Date(value))
  return [Math.floor(value / 3600), Math.floor(value / 60) % 60, value % 60].map(p => String(p).padStart(2, '0')).join(':')
}

export default function ScientistTrafficTemporalPage() {
  const { datasetId, fileId, jobId } = useParams()
  return <TemporalWorkspace key={`${datasetId}:${fileId}:${jobId}`} {...{ datasetId, fileId, jobId }} />
}

function TemporalWorkspace({ datasetId, fileId, jobId }) {
  const { state } = useLocation()
  const [query] = useSearchParams()
  const { source, result, busy, error, captureJob, execute } = useTrafficTemporalAggregation(datasetId, fileId, jobId)
  const [chosen, setChosen] = useState(null)
  const [checked, setChecked] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [saved, setSaved] = useState(false)
  const preferredWidth = RESOLUTIONS.find(([width]) => width === state?.resolution)?.[0]
  const [tab, setTab] = useState(preferredWidth)
  const [session, setSession] = useState(state?.sessionId || '')
  const filePath = `/scientist/datasets/${datasetId}/files/${fileId}`
  const route = (id) => `${filePath}/traffic-temporal/${id}`
  const resolutions = chosen ?? (source?.prepared ?? source?.saved)?.summary.map(row => row.resolution)
    ?? RESOLUTIONS.map(([width]) => width)
  const matching = result && result.summary.length === resolutions.length && result.summary.every(row => resolutions.includes(row.resolution))
  const output = matching ? result : null
  const valid = output?.summary.some(row => row.windows > 0)
  const isSaved = saved || (source?.saved && output === source.saved)
  const shownWidth = output?.summary.some(row => row.resolution === tab) ? tab : output?.summary[0]?.resolution
  const selected = output?.sessions.find(row => row.id === session) ?? output?.sessions[0]
  const rows = selected?.windows[shownWidth] ?? []
  const capturing = captureJob && ['QUEUED', 'RUNNING'].includes(captureJob.status)
  const config = { resolutions, confirmed }

  function toggle(width) {
    setChosen(resolutions.includes(width) ? resolutions.filter(value => value !== width) : [...resolutions, width])
    setChecked(false)
    setConfirmed(false)
    setSaved(false)
  }

  return <div className="sci-page sci-training-page">
    <ScientistBackLink to={state?.from || `${filePath}/train?feature=results#traffic-features`}>
      Quay lại lưu lượng giao thông
    </ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Clock3 size={25} aria-hidden="true" /></div>
      <div className="sci-training-hero__text"><h1>Tổng hợp thời gian</h1>
        <p>{source?.dataset_label ?? 'Thực nghiệm lưu lượng'} · Sự kiện qua đường đếm của từng phiên ghi</p></div>
    </header>
    <TrafficWorkflowNav base={route(jobId)} active="temporal" />
    {busy === 'load' && <div className="sci-state" role="status">Đang tải nguồn dữ liệu…</div>}
    {error && <p className="sci-state sci-state--error" role="alert">{error}</p>}
      {source && !source.ready && <section className="admin-card"><div className="sci-card-body">
        <h2>Sự kiện qua đường đếm</h2>
        <p>Lượt cũ chưa lưu đầy đủ sự kiện. Tính lại lưu lượng bằng đường đếm và cấu hình đã lưu để tạo nguồn cho bước này.</p>
        <button type="button" className="sci-training-button" disabled={Boolean(busy || capturing)}
          onClick={() => execute('capture')}>Tính lại lưu lượng để lưu sự kiện</button>
        {capturing && <p role="status">Đang tính lại · {captureJob.completed_sessions ?? 0}/{captureJob.total_sessions} phiên</p>}
        {captureJob?.status === 'FAILED' && <p role="alert">{captureJob.error || 'Không tính lại được lưu lượng.'}</p>}
        {captureJob?.status === 'COMPLETED' && <Link className="sci-action-chip" to={route(captureJob.id)} state={state}>
          Mở kết quả đếm mới <ArrowRight size={16} />
        </Link>}
      </div></section>}
      {source?.ready && <section className="admin-card"><div className="sci-card-body sci-temporal-config">
        <h2>Cấu hình tổng hợp</h2>
        <p>Ba độ phân giải được chuẩn bị cùng lượt đếm. Bạn có thể xem ngay bên dưới hoặc chọn lại cấu hình để tổng hợp riêng.</p>
        <fieldset className="sci-temporal-config__choices" disabled={Boolean(busy)}>
          <legend>Độ phân giải đầu vào</legend>
          {RESOLUTIONS.map(([width, code, label]) => <label key={width} className="sci-temporal-config__choice" data-selected={resolutions.includes(width)}>
            <input type="checkbox" checked={resolutions.includes(width)} onChange={() => toggle(width)} />
            <span>{code}</span><strong>{label}</strong>
          </label>)}
        </fieldset>
        <div className="sci-temporal-config__actions">
          <button type="button" className="btn-secondary" disabled={Boolean(busy) || !resolutions.length}
            onClick={async () => { const response = await execute('validate', config); setChecked(Boolean(response)); setConfirmed(false) }}>Kiểm tra cấu hình</button>
          <label className="sci-temporal-config__confirm"><input type="checkbox" checked={confirmed} disabled={!checked || Boolean(busy)}
            onChange={event => setConfirmed(event.target.checked)} /> Xác nhận cấu hình</label>
          <button type="button" className="sci-training-button" disabled={!confirmed || Boolean(busy)}
            onClick={async () => { if (await execute('run', config)) setSaved(false) }}>Tổng hợp thời gian</button>
          <button type="button" className="btn-secondary" disabled={(!confirmed && output !== source.prepared) || !valid || isSaved || Boolean(busy)}
            onClick={async () => { if (await execute('save', { ...config, confirmed: true })) setSaved(true) }}>{isSaved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
        </div>
        {checked && !busy && <p role="status">Cấu hình hợp lệ. Bước trượt: 30 giây.</p>}
        {busy && busy !== 'load' && <p role="status">Đang xử lý…</p>}
      </div></section>}
      {output && <section className="admin-card"><div className="sci-card-body">
        <h2>Kết quả tổng hợp</h2>
        <div className="sci-table-wrap"><table className="sci-table">
          <thead><tr>{['Cấu hình', 'Độ phân giải', 'Bước trượt', 'Số phiên hợp lệ', 'Số cửa sổ hợp lệ'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{RESOLUTIONS.filter(([width]) => resolutions.includes(width)).map(([width, code, label]) => {
            const stats = output.summary.find(row => row.resolution === width)
            return <tr key={width}><th scope="row">{code}</th><td>{label}</td><td>30 giây</td><td>{numbers.format(stats.sessions)}</td><td>{numbers.format(stats.windows)}</td></tr>
          })}</tbody>
        </table></div>
        <div className="validation-actions" aria-label="Kết quả theo độ phân giải">
          {RESOLUTIONS.map(([width, code, label]) => <button type="button" key={width}
            className={width === shownWidth ? 'sci-training-button' : 'btn-secondary'} aria-pressed={width === shownWidth}
            disabled={!resolutions.includes(width)} onClick={() => setTab(width)}>{code} — {label}</button>)}
        </div>
        <label>Phiên ghi <select className="sci-dataset-select" value={selected?.id ?? ''} onChange={event => setSession(event.target.value)}>
          {output.sessions.map(row => <option key={row.id} value={row.id}>{row.filename}</option>)}
        </select></label>
        <p>Giờ Athens với mốc tuyệt đối; HH:mm:ss tính từ đầu phiên với mốc tương đối. Cửa sổ thiếu quan sát không xuất hiện trong bảng.</p>
        {!rows.length ? <p role="status">Phiên này không có cửa sổ hợp lệ ở độ phân giải đã chọn.</p> :
          <div className="sci-table-wrap"><table className="sci-table">
            <thead><tr>{['STT', 'Bắt đầu cửa sổ', 'Kết thúc cửa sổ', 'Traffic Volume (xe)', 'Traffic Flow (xe/phút)'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
            <tbody>{rows.map((row, index) => <tr key={row.start}><td>{index + 1}</td><td>{formatTime(row.start, source.time_zone)}</td><td>{formatTime(row.end, source.time_zone)}</td><td>{numbers.format(row.volume)}</td><td>{numbers.format(row.flow)}</td></tr>)}</tbody>
          </table></div>}
        {valid && (isSaved ? <Link className="sci-training-button" to={trafficWorkflowPath(route(jobId), query, 'input')}>Xây dựng đặc trưng đầu vào <ArrowRight size={16} /></Link>
          : <button type="button" className="sci-training-button" disabled title="Lưu kết quả để tiếp tục">Xây dựng đặc trưng đầu vào <ArrowRight size={16} /></button>)}
      </div></section>}
  </div>
}
