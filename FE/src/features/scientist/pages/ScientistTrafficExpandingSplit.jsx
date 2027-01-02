import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTrafficExpandingSplit } from '../../../hooks/useTrafficExpandingSplit'
import { duration, number, timeLabel } from './TrafficLagSampleDetail'

const RESOLUTIONS = { 30: 'A1 — 30 giây', 60: 'A2 — 1 phút', 120: 'A3 — 2 phút' }
const PARTS = { train: 'Train', validation: 'Validation', test: 'Test' }
const FIELDS = {
  initial_train_days: 'Ngày Train ban đầu', validation_days: 'Ngày Validation mỗi Fold',
  test_days: 'Ngày Test', expansion_step: 'Bước mở rộng (ngày)',
}

function Table({ headings, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headings.map(heading => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

export default function ScientistTrafficExpandingSplit({ datasetId, fileId, jobId, targetId }) {
  const [query] = useSearchParams()
  const queryFor = stage => `?${new URLSearchParams({ ...Object.fromEntries(query), stage })}`
  const { source, report, settings, valid, busy, error, change, run } =
    useTrafficExpandingSplit(datasetId, fileId, jobId, targetId)
  const [width, setWidth] = useState(30)
  const [horizon, setHorizon] = useState(null)
  const [fold, setFold] = useState('')
  const [part, setPart] = useState('train')
  const horizons = source?.config.horizons ?? []
  const activeHorizon = horizon ?? horizons[0]
  const stages = report?.results.find(row => row.resolution === width && row.horizon === activeHorizon)?.stages
  const stage = stages?.find(row => row.name === fold) ?? stages?.[0]
  const activePart = stage?.parts[part] ? part : 'train'
  const samples = stage?.parts[activePart]
  const generated = Boolean(report?.results[0]?.stages[0]?.parts.train.x)

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={queryFor('sync')}>Quay lại đồng bộ dữ liệu</Link>
    <h2>Expanding Window Validation</h2>
    {!targetId && <p role="status">Hãy lưu dữ liệu đồng bộ trước khi chia.</p>}
    {busy && <p role="status">Đang xử lý…</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {source && <>
      <p>{source.config.dataset_label ?? 'pNEUMA'} ? · {source.config.input_steps} Input Steps · Target Window {duration(source.config.window)} · Không xáo trộn</p>
      <h3>Thống kê theo ngày thu thập</h3>
      <Table headings={['Ngày thu thập', 'Số phiên ghi', ...horizons.map(h => `Mẫu +${h}s`)]}>
        {source.days.map(row => <tr key={row.date}><th scope="row">{row.date}</th><td>{number.format(row.sessions)}</td>
          {horizons.map(h => <td key={h}>{number.format(row.samples[h])}</td>)}</tr>)}
      </Table>
      <h3>Cấu hình chia theo ngày</h3>
      <div className="sci-fixed-filter">
        {Object.entries(FIELDS).map(([key, label]) => <label key={key} className="sci-fixed-filter__field">
          {label}<input className="admin-input" type="number" min="1" step="1" value={settings[key]} disabled={busy}
            onChange={event => change(key, event.target.value)} />
        </label>)}
      </div>
      {!valid && <p role="status">Mỗi số ngày phải là số nguyên dương.</p>}
      <div className="sci-temporal-config__actions">
        <button className="btn-secondary" type="button" disabled={busy || !valid} onClick={() => run('validate')}>Kiểm tra cấu hình</button>
        <button className="sci-training-button" type="button" disabled={busy || !report?.valid} onClick={() => run('run')}>Chia dữ liệu</button>
        <button className="btn-secondary" type="button" disabled={busy || !report?.valid || !generated || report.saved}
          onClick={() => run('save')}>{report?.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
      </div>
    </>}
    {report && <>
      <h3>Lịch chia theo ngày · {report.folds.length - 1} Fold xác thực</h3>
      <Table headings={['Giai đoạn', ...source.days.map(row => row.date)]}>
        {report.folds.map(item => <tr key={item.name}><th scope="row">{item.name}</th>
          {source.days.map(({ date }) => {
            const name = Object.keys(PARTS).find(key => item[key]?.includes(date))
            return <td key={date}>{name ? <span className={`sci-expanding-part sci-expanding-part--${name}`}>{PARTS[name]}</span> : '—'}</td>
          })}</tr>)}
      </Table>
      {report.errors.length > 0 && <div role="alert" className="sci-state sci-state--error">
        <strong>Không thể chia: có tập rỗng.</strong>
        <ul>{report.errors.map(message => <li key={message}>{message}</li>)}</ul>
      </div>}
      <h3>Kết quả theo cấu hình</h3>
      <div className="sci-fixed-filter">
        <label className="sci-fixed-filter__field">Input Resolution <select className="sci-dataset-select" value={width}
          onChange={event => setWidth(Number(event.target.value))}>
          {Object.entries(RESOLUTIONS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label className="sci-fixed-filter__field">Forecast Horizon <select className="sci-dataset-select" value={activeHorizon}
          onChange={event => setHorizon(Number(event.target.value))}>
          {horizons.map(h => <option key={h} value={h}>{duration(h)}</option>)}
        </select></label>
      </div>
      <Table headings={['Giai đoạn', 'Số ngày Train', 'Mẫu Train', 'Mẫu Validation', 'Mẫu Test']}>
        {stages?.map((item, idx) => <tr key={item.name}><th scope="row">{item.name}</th><td>{report.folds[idx].train.length}</td>
          {Object.keys(PARTS).map(name => <td key={name}>{item.parts[name] ? number.format(item.parts[name].count) : '—'}</td>)}
        </tr>)}
      </Table>
      {generated && stage && <>
        <h3>Xem tập dữ liệu</h3>
        <div className="sci-fixed-filter">
          <label className="sci-fixed-filter__field">Giai đoạn <select className="sci-dataset-select" value={stage.name}
            onChange={event => { setFold(event.target.value); setPart('train') }}>
            {stages.map(item => <option key={item.name}>{item.name}</option>)}
          </select></label>
          <label className="sci-fixed-filter__field">Tập dữ liệu <select className="sci-dataset-select" value={activePart}
            onChange={event => setPart(event.target.value)}>
            {Object.keys(stage.parts).map(name => <option key={name} value={name}>{PARTS[name]}</option>)}
          </select></label>
        </div>
        <Table headings={['STT', 'Ngày thu thập', 'Session ID', 'Thời điểm dự báo',
          ...Array.from({ length: source.config.input_steps }, (_, index) => `Lag ${index + 1}`), 'Target (xe/phút)']}>
          {samples.metadata.map((key, index) => <tr key={`${key.session_id}-${key.origin}`}>
            <td>{index + 1}</td><td>{key.date}</td><td>{key.session_id}</td><td>{timeLabel(key.origin, source.config.time_zone)}</td>
            {samples.x[index].map((value, lag) => <td key={lag}>{number.format(value)}</td>)}<td>{number.format(samples.y[index])}</td>
          </tr>)}
        </Table>
      </>}
      {report.saved && <div><Link className="sci-training-button" to={`${queryFor('preprocess')}&split_id=${report.id}`}>Tiền xử lý dữ liệu</Link></div>}
    </>}
  </div></section>
}
