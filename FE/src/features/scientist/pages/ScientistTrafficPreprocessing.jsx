import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTrafficPreprocessing } from '../../../hooks/useTrafficPreprocessing'
import { duration, timeLabel } from './TrafficLagSampleDetail'

const RESOLUTIONS = { 30: 'A1 — 30 giây', 60: 'A2 — 1 phút', 120: 'A3 — 2 phút' }
const PARTS = { train: 'Train', validation: 'Validation', test: 'Test' }
const methods = { none: 'None — Không chuẩn hóa', minmax: 'Min-Max Scaling', standard: 'Standard Scaling' }
const display = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 8 })

function Table({ headings, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headings.map(heading => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

export default function ScientistTrafficPreprocessing({ datasetId, fileId, jobId, targetId, splitId }) {
  const [query] = useSearchParams()
  const queryFor = stage => `?${new URLSearchParams({ ...Object.fromEntries(query), stage })}`
  const { source, result, busy, error, method, run, changeMethod } =
    useTrafficPreprocessing(datasetId, fileId, jobId, targetId, splitId)
  const [width, setWidth] = useState(30)
  const [horizon, setHorizon] = useState(null)
  const [fold, setFold] = useState('')
  const [part, setPart] = useState('train')
  const [view, setView] = useState('before')
  const config = source?.config
  const activeHorizon = horizon ?? config?.horizons[0]
  const match = row => row.resolution === width && row.horizon === activeHorizon
  const stages = result?.before.find(match)?.stages
  const stage = stages?.find(row => row.name === fold) ?? stages?.[0]
  const selectedPart = stage?.parts[part] ? part : 'train'
  const issues = result?.audit.issues.filter(issue => (issue.resolution == null || issue.resolution === width)
    && (issue.horizon == null || issue.horizon === activeHorizon)
    && (issue.fold == null || issue.fold === stage?.name) && (issue.part == null || issue.part === selectedPart)) ?? []
  const after = result?.after?.find(match)?.stages.find(row => row.name === stage?.name)
  const data = view === 'after' && after ? after.parts[selectedPart] : stage?.parts[selectedPart]

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={queryFor('split')}>Quay lại chia dữ liệu</Link>
    {!splitId && <p role="status">Hãy lưu bộ chia trước khi tiền xử lý.</p>}
    {busy && <p role="status">Đang xử lý…</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {config && <>
      <h2>Cấu hình tiền xử lý</h2>
      <p>{config.dataset_label ?? 'pNEUMA'} ? · Fixed Input Steps ({config.input_steps} bước) · Expanding Window Validation</p>
      <p>Target Window: {duration(config.window)} · Forecast Horizon: {config.horizons.map(duration).join(', ')}</p>
      <Table headings={['Input Resolution', 'Input History']}>
        {config.inputs.map(row => <tr key={row.resolution}><td>{RESOLUTIONS[row.resolution]}</td><td>{duration(row.input_history)}</td></tr>)}
      </Table>
      <div className="sci-fixed-filter"><label className="sci-fixed-filter__field">Chuẩn hóa đặc trưng
        <select className="sci-dataset-select" value={method} disabled={busy} onChange={event => changeMethod(event.target.value)}>
          {Object.entries(methods).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
      </div>
      <p>Mặc định không chuẩn hóa cho các mô hình cây. Nếu chọn scaler, chỉ fit trên Train của từng Fold; Target luôn giữ nguyên.</p>
      <div className="sci-temporal-config__actions">
        <button className="btn-secondary" type="button" disabled={busy} onClick={() => run('validate')}>Kiểm tra dữ liệu</button>
        <button className="sci-training-button" type="button" disabled={busy || !result?.audit.valid} onClick={() => run('run')}>Tiền xử lý dữ liệu</button>
        <button className="btn-secondary" type="button" disabled={busy || !result?.after || !result.audit.valid || result.saved}
          onClick={() => run('save')}>{result?.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
      </div>
    </>}
    {result && <>
      <h3>Kiểm tra chất lượng dữ liệu</h3>
      <p role="status">{result.audit.valid ? 'Tất cả các tập đạt kiểm tra.' : `Phát hiện ${result.audit.issues.length} lỗi trên toàn bộ dữ liệu. Không thể tiền xử lý hoặc lưu.`}</p>
      <div className="sci-fixed-filter">
        <label className="sci-fixed-filter__field">Input Resolution <select className="sci-dataset-select" value={width}
          onChange={event => setWidth(Number(event.target.value))}>
          {Object.entries(RESOLUTIONS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label className="sci-fixed-filter__field">Forecast Horizon <select className="sci-dataset-select" value={activeHorizon}
          onChange={event => setHorizon(Number(event.target.value))}>
          {config.horizons.map(h => <option key={h} value={h}>{duration(h)}</option>)}
        </select></label>
        <label className="sci-fixed-filter__field">Fold <select className="sci-dataset-select" value={stage?.name ?? ''}
          onChange={event => { setFold(event.target.value); setPart('train') }}>
          {stages?.map(row => <option key={row.name}>{row.name}</option>)}
        </select></label>
        <label className="sci-fixed-filter__field">Tập dữ liệu <select className="sci-dataset-select" value={selectedPart}
          onChange={event => setPart(event.target.value)}>
          {Object.keys(stage?.parts ?? {}).map(name => <option key={name} value={name}>{PARTS[name]}</option>)}
        </select></label>
      </div>
      <Table headings={['Nội dung', 'Số lỗi', 'Trạng thái']}>
        {result.audit.checks.map(check => {
          const count = issues.filter(issue => issue.check === check).length
          return <tr key={check}><td>{check}</td><td>{count}</td><td>{count ? 'Fail' : 'Pass'}</td></tr>
        })}
      </Table>
      {issues.length > 0 && <ul>{issues.map((issue, index) => <li key={index}>{issue.check}: {issue.detail}</li>)}</ul>}
      <h3>Kết quả tiền xử lý</h3>
      <Table headings={['Cấu hình', 'Forecast Horizon', 'Fold', 'Tập dữ liệu', 'Số mẫu', 'Số đặc trưng', 'Trạng thái']}>
        {result.audit.counts.map(row => <tr key={`${row.resolution}-${row.horizon}-${row.fold}-${row.part}`}>
          <td>{RESOLUTIONS[row.resolution]}</td><td>{duration(row.horizon)}</td><td>{row.fold}</td><td>{PARTS[row.part]}</td>
          <td>{row.samples}</td><td>{row.features}</td><td>{result.saved ? 'Sẵn sàng' : result.after ? 'Đã xử lý' :
            result.audit.valid ? 'Đạt kiểm tra' : 'Chưa sẵn sàng'}</td>
        </tr>)}
      </Table>
      {data && <>
        <label>Xem dữ liệu <select className="sci-dataset-select" value={after ? view : 'before'} onChange={event => setView(event.target.value)}>
          <option value="before">Trước tiền xử lý</option><option value="after" disabled={!after}>Sau tiền xử lý</option>
        </select></label>
        <Table headings={['STT', 'Session ID', 'Thời điểm dự báo',
          ...Array.from({ length: config.input_steps }, (_, index) => `Lag ${index + 1}`), 'Target (xe/phút)']}>
          {data.metadata.map((row, index) => <tr key={index}>
            <td>{index + 1}</td><td>{row.session_id}</td><td>{timeLabel(row.origin, config.time_zone)}</td>
            {Array.from({ length: config.input_steps }, (_, lag) => <td key={lag}>{format(data.x[index]?.[lag])}</td>)}
            <td>{format(data.y[index])}</td>
          </tr>)}
        </Table>
      </>}
      {result.saved && <div><Link className="sci-training-button" to={`${queryFor('model')}&method=${result.method}`}>Cấu hình mô hình</Link></div>}
    </>}
  </div></section>
}

function format(value) {
  return value == null ? '—' : typeof value === 'number' ? display.format(value) : String(value)
}
