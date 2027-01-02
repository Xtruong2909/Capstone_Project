import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useSampleAlignment } from '../../../hooks/useSampleAlignment'
import { duration, number, timeLabel } from './TrafficLagSampleDetail'

const LABELS = { 30: 'A1 — 30 giây', 60: 'A2 — 1 phút', 120: 'A3 — 2 phút' }

function Table({ headings, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headings.map(heading => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

export default function ScientistSampleAlignment({ datasetId, fileId, jobId, targetId, back }) {
  const { data, busy, error, run } = useSampleAlignment(datasetId, fileId, jobId, targetId)
  const [query] = useSearchParams()
  const [horizon, setHorizon] = useState('')
  const [width, setWidth] = useState(30)
  const [session, setSession] = useState('')
  const config = data?.config
  const dateTime = new Intl.DateTimeFormat('vi-VN', { timeZone: config?.time_zone ?? 'Europe/Athens', dateStyle: 'short', timeStyle: 'medium' })
  const results = data?.horizons
  const selected = results?.find(row => row.horizon === Number(horizon)) ?? results?.[0]
  const samples = selected?.configurations.find(row => row.resolution === width)?.samples ?? []
  const sessions = [...new Set(samples.map(row => row.session_id))]
  const rows = session ? samples.filter(row => row.session_id === session) : samples
  const splitQuery = new URLSearchParams(query)
  splitQuery.set('stage', 'split')

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={back}>Quay lại Target Construction</Link>
    <h2>Đồng bộ dữ liệu thực nghiệm</h2>
    {!targetId && <p role="status">Hãy mở bộ Target và chọn Đồng bộ dữ liệu thực nghiệm từ kết quả đã lưu.</p>}
    {busy && <p role="status">Đang xử lý…</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {config && <>
      <p>Dataset: <strong>{config.dataset_label ?? 'pNEUMA'}</strong> · {config.dataset_id}</p>
      <p>Fixed Input Steps · {config.input_steps} bước · Target Window {duration(config.window)} · Stride {config.stride} giây</p>
      <Table headings={['Input Resolution', 'Input History']}>
        {config.inputs.map(row => <tr key={row.resolution}><td>{LABELS[row.resolution]}</td><td>{duration(row.input_history)}</td></tr>)}
      </Table>
      <p>Forecast Horizon: {config.horizons.map(duration).join(', ')}</p>
      <div className="sci-temporal-config__actions">
        <button type="button" className="sci-training-button" disabled={busy || data.saved} onClick={() => run('run')}>Đồng bộ dữ liệu</button>
        <button type="button" className="btn-secondary" disabled={busy || !results || data.saved} onClick={() => run('save')}>
          {data.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
      </div>
    </>}
    {results && <>
      <h3>Thống kê đồng bộ</h3>
      <Table headings={['Forecast Horizon', 'Cấu hình', 'Mẫu ban đầu', 'Mẫu sau đồng bộ', 'Mẫu bị loại', 'Tỷ lệ giữ lại']}>
        {results.flatMap(result => result.configurations.map(row => <tr key={`${result.horizon}-${row.resolution}`}>
          <td>{duration(result.horizon)}</td><td>{LABELS[row.resolution]}</td><td>{number.format(row.before)}</td>
          <td>{number.format(row.after)}</td><td>{number.format(row.removed)}</td>
          <td>{row.retention == null ? 'Không xác định' : `${number.format(row.retention)}%`}</td>
        </tr>))}
      </Table>
      <h3>Dữ liệu sau đồng bộ</h3>
      <div className="sci-fixed-filter">
        <label className="sci-fixed-filter__field">Forecast Horizon <select className="sci-dataset-select" value={selected.horizon}
          onChange={event => { setHorizon(event.target.value); setSession('') }}>
          {results.map(row => <option key={row.horizon} value={row.horizon}>{duration(row.horizon)}</option>)}
        </select></label>
        <label className="sci-fixed-filter__field">Input Resolution <select className="sci-dataset-select" value={width}
          onChange={event => setWidth(Number(event.target.value))}>
          {Object.entries(LABELS).map(([resolution, label]) => <option key={resolution} value={resolution}>{label}</option>)}
        </select></label>
        <label className="sci-fixed-filter__field">Phiên ghi <select className="sci-dataset-select" value={session}
          onChange={event => setSession(event.target.value)}>
          <option value="">Tất cả phiên</option>
          {sessions.map(id => <option key={id} value={id}>{id}</option>)}
        </select></label>
      </div>
      {rows.length ? <Table headings={['STT', 'Session ID', 'Thời điểm dự báo', ...rows[0].lags.map((_, i) => `Lag ${i + 1}`), 'Target (xe/phút)']}>
        {rows.map((row, i) => <tr key={`${row.session_id}-${row.origin}`}>
          <td>{i + 1}</td><td>{row.session_id}</td>
          <td>{typeof row.origin === 'number' ? timeLabel(row.origin) : dateTime.format(new Date(row.origin))}</td>
          {row.lags.map((value, lag) => <td key={lag}>{number.format(value)}</td>)}<td>{number.format(row.target)}</td>
        </tr>)}
      </Table> : <p role="status">{selected.configurations.some(row => !row.before)
        ? 'Không có mẫu chung: ít nhất một cấu hình không có Input và Target hợp lệ ở Horizon này.'
        : 'Không có mẫu chung: các cấu hình không cùng phiên và thời điểm dự báo hợp lệ ở Horizon này.'}</p>}
      {data.saved && results.some(row => row.keys.length > 0) && <div>
        <Link className="sci-training-button" to={`?${splitQuery}`}>Chia dữ liệu</Link>
      </div>}
    </>}
  </div></section>
}
