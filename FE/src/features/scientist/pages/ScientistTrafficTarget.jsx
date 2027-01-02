import { useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { useTrafficTarget } from '../../../hooks/useTrafficTarget'
import { SampleDetail, timeLabel } from './TrafficLagSampleDetail'
import ScientistSampleAlignment from './ScientistSampleAlignment'
import ScientistTrafficExpandingSplit from './ScientistTrafficExpandingSplit'
import ScientistTrafficPreprocessing from './ScientistTrafficPreprocessing'
import ScientistTrafficModelConfiguration from './ScientistTrafficModelConfiguration'
import ScientistTrafficTuning from './ScientistTrafficTuning'
import ScientistTrafficFinalTraining from './ScientistTrafficFinalTraining'
import ScientistTrafficTestPrediction from './ScientistTrafficTestPrediction'
import ScientistTrafficModelEvaluation from './ScientistTrafficModelEvaluation'

const formatter = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const display = value => value == null ? 'Thiếu dữ liệu' : formatter.format(value)
const RESOLUTION_LABELS = { 30: 'A1 — 30 giây', 60: 'A2 — 1 phút', 120: 'A3 — 2 phút' }

function Table({ headers, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headers.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

export default function ScientistTrafficTarget({ datasetId, fileId, jobId, source, count, sync }) {
  const { pathname } = useLocation()
  const [query] = useSearchParams()
  const { window, horizons, report, busy, error, valid, run, changeWindow, changeHorizons } =
    useTrafficTarget(datasetId, fileId, jobId, count)
  const [sessionId, setSession] = useState(source.sessions[0]?.id ?? '')
  const [width, setWidth] = useState(30)
  const [horizon, setHorizon] = useState(null)
  const [origin, setOrigin] = useState(null)
  const target = report?.targets
  const joined = report?.joined
  const offsets = report?.config.horizons ?? []
  const selectedHorizon = offsets.includes(horizon) ? horizon : offsets[0]
  const rows = target?.sessions[sessionId] ?? []
  const configuration = joined?.configurations.find(row => row.resolution === width)
  const samples = configuration?.sessions.find(row => row.id === sessionId)?.samples ?? []
  const sample = samples.find(row => row.origin === origin)
  const targetWindows = rows.find(row => row.origin === origin)?.values
  const sessionFilter = <label className="sci-fixed-filter__field">Phiên ghi <select className="sci-dataset-select" value={sessionId}
    onChange={event => { setSession(event.target.value); setOrigin(null) }}>
    {source.sessions.map(row => <option key={row.id} value={row.id}>{row.filename}</option>)}
  </select></label>

  if (!source.saved_steps.includes(count)) return <p className="sci-state">Hãy lưu bộ đặc trưng Fixed Input Steps trước khi xây dựng Target.</p>
  if (['model-evaluation', 'research-comparison'].includes(query.get('stage'))) return <ScientistTrafficModelEvaluation
    {...{ datasetId, fileId, jobId }} targetId={query.get('target')} splitId={query.get('split_id')} method={query.get('method') || 'none'} />
  if (query.get('stage') === 'test-prediction') return <ScientistTrafficTestPrediction
    {...{ datasetId, fileId, jobId }} targetId={query.get('target')} splitId={query.get('split_id')} method={query.get('method') || 'none'} />
  if (query.get('stage') === 'final-training') return <ScientistTrafficFinalTraining
    {...{ datasetId, fileId, jobId }} targetId={query.get('target')} splitId={query.get('split_id')} method={query.get('method') || 'none'} />
  if (query.get('stage') === 'tuning') return <ScientistTrafficTuning
    {...{ datasetId, fileId, jobId }} targetId={query.get('target')} splitId={query.get('split_id')} method={query.get('method') || 'none'} />
  if (query.get('stage') === 'model') return <ScientistTrafficModelConfiguration
    {...{ datasetId, fileId, jobId }} targetId={query.get('target')} splitId={query.get('split_id')} method={query.get('method') || 'none'} />
  if (query.get('stage') === 'preprocess') return <ScientistTrafficPreprocessing
    {...{ datasetId, fileId, jobId }} targetId={query.get('target')} splitId={query.get('split_id')} />
  if (query.get('stage') === 'split') return <ScientistTrafficExpandingSplit
    {...{ datasetId, fileId, jobId }} targetId={query.get('target') || report?.id} />
  if (sync) return <ScientistSampleAlignment
    {...{ datasetId, fileId, jobId }} targetId={query.get('target') || report?.id}
    back={`?input_steps=${count}`} />

  return <>
    <section className="admin-card"><div className="sci-card-body sci-temporal-config">
      <h2>Cấu hình Target</h2>
      <p>Lưu lượng phương tiện (xe/phút) · {count} Input Steps · Stride {source.stride} giây</p>
      <p>Cửa sổ Target kết thúc tại mốc dự báo cộng Horizon. Chỉ đếm xe trong cửa sổ này, không cộng dồn từ mốc dự báo.</p>
      <fieldset disabled={busy} className="sci-target-config">
        <legend>Thời lượng (giây)</legend>
        <div className="sci-fixed-controls">
          <label>Target Window <input type="number" min="1" step="1" className="admin-input" value={window}
            onChange={event => changeWindow(event.target.value)} /></label>
          {horizons.map((value, index) => <div className="sci-target-horizon" key={index}>
            <label>Horizon {index + 1}<input type="number" min="1" step="1" className="admin-input" value={value}
              onChange={event => changeHorizons(horizons.map((old, idx) => idx === index ? event.target.value : old))} /></label>
            <button type="button" className="btn-secondary" disabled={horizons.length === 1} aria-label={`Xóa Horizon ${index + 1}`}
              onClick={() => changeHorizons(horizons.filter((_, idx) => idx !== index))}>×</button>
          </div>)}
          <button type="button" className="btn-secondary" onClick={() => changeHorizons([...horizons, ''])}>Thêm Horizon</button>
        </div>
      </fieldset>
      {!valid && <p role="status">Nhập thời lượng nguyên dương. Các Horizon phải khác nhau và không nhỏ hơn Target Window.</p>}
      <div className="sci-temporal-config__actions">
        <button type="button" className="btn-secondary" disabled={!valid || busy} onClick={() => run('validate')}>Kiểm tra cấu hình</button>
        <button type="button" className="sci-training-button" disabled={!report || busy} onClick={() => run('build')}>Xây dựng Target</button>
        <button type="button" className="btn-secondary" disabled={!target || busy} onClick={() => run('merge')}>Ghép Input và Target</button>
        <button type="button" className="btn-secondary" disabled={!joined || report.saved || busy} onClick={() => run('save')}>
          {joined && report.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
      </div>
      {busy && <p role="status">Đang xử lý…</p>}
      {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
      {report && !target && <p role="status">Cấu hình hợp lệ. Có thể xây dựng Target.</p>}
    </div></section>

    {target && <section className="admin-card"><div className="sci-card-body sci-temporal-config">
      <h2>Dữ liệu Target</h2>
      <Table headers={['Forecast Horizon (giây)', 'Target Window (giây)', 'Hợp lệ', 'Không hợp lệ']}>
        {target.summary.map(row => <tr key={row.horizon}><th scope="row">{row.horizon}</th><td>{report.config.window}</td>
          <td>{display(row.valid)}</td><td>{display(row.invalid)}</td></tr>)}
      </Table>
      <div className="sci-fixed-filter">
        {sessionFilter}
        <label className="sci-fixed-filter__field">Forecast Horizon <select className="sci-dataset-select" value={selectedHorizon}
          onChange={event => setHorizon(Number(event.target.value))}>
          {offsets.map(h => <option key={h} value={h}>+{h} giây</option>)}
        </select></label>
      </div>
      {rows.length ? <Table headers={['STT', 'Thời điểm dự báo', 'Bắt đầu Target', 'Kết thúc Target', 'Volume (xe)', 'Flow (xe/phút)', 'Trạng thái']}>
        {rows.map((row, index) => {
          const value = row.values[selectedHorizon]
          return <tr key={row.origin}><td>{index + 1}</td><td>{timeLabel(row.origin, source.time_zone)}</td><td>{timeLabel(value.start, source.time_zone)}</td>
            <td>{timeLabel(value.end, source.time_zone)}</td><td>{display(value.volume)}</td><td>{display(value.flow)}</td>
            <td>{value.flow == null ? 'Thiếu quan sát' : 'Hợp lệ'}</td></tr>
        })}
      </Table> : <p>Phiên này không có mốc dự báo từ bộ Input đã lưu.</p>}
    </div></section>}

    {joined && <section className="admin-card"><div className="sci-card-body sci-temporal-config">
      <h2>Input và Target theo độ phân giải</h2>
      <Table headers={['Cấu hình', ...offsets.map(h => `+${h} giây`)]}>
        {joined.configurations.map(row => <tr key={row.resolution}><th scope="row">{RESOLUTION_LABELS[row.resolution]}</th>
          {offsets.map(h => <td key={h}>{display(row.valid[h])}</td>)}</tr>)}
        <tr><th scope="row">Số mẫu chung</th>{offsets.map(h => <td key={h}>{display(joined.common[h].length)}</td>)}</tr>
      </Table>
      <div className="sci-fixed-filter">
        <div className="sci-fixed-filter__options" role="group" aria-label="Độ phân giải đầu vào">
          {joined.configurations.map(row => <button key={row.resolution} type="button" aria-pressed={width === row.resolution}
            onClick={() => { setWidth(row.resolution); setOrigin(null) }}>{RESOLUTION_LABELS[row.resolution]}</button>)}
        </div>
        {sessionFilter}
      </div>
      {offsets.some(h => !samples.some(row => row.targets[h] != null)) &&
        <p role="status">Không đủ lịch sử đầu vào hoặc quan sát Target cho Horizon: {offsets.filter(h =>
          !samples.some(row => row.targets[h] != null)).map(h => `+${h} giây`).join(', ')}.</p>}
      {samples.length > 0 && <Table headers={['Thời điểm dự báo', ...samples[0].lags.map((_, idx) => `Lag ${idx + 1}`),
        ...offsets.map(h => `Target +${h}s`)]}>
        {samples.map(row => <tr key={row.origin} data-selected={row.origin === origin}>
          <td><button className="sci-fixed-origin" type="button" aria-pressed={row.origin === origin}
            onClick={() => setOrigin(row.origin)}>{timeLabel(row.origin, source.time_zone)}</button></td>
          {row.lags.map((value, idx) => <td key={idx}>{display(value)}</td>)}
          {offsets.map(h => <td key={h}>{display(row.targets[h])}</td>)}</tr>)}
      </Table>}
      {sample && <SampleDetail timeZone={source.time_zone} sample={sample} config={configuration} steps={count} targetWindows={targetWindows} />}
      {report.saved && <div className="validation-actions">
        <Link className="sci-training-button" to={`${pathname}?input_steps=${count}&stage=sync&target=${report.id}`}>Đồng bộ dữ liệu thực nghiệm</Link>
      </div>}
    </div></section>}
  </>
}
