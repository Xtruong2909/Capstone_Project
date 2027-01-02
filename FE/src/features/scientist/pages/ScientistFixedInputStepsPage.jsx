import { useState } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import { ArrowRight, Layers3 } from 'lucide-react'
import { useFixedInputSteps } from '../../../hooks/useFixedInputSteps'
import ScientistBackLink from '../components/ScientistBackLink'
import TrafficWorkflowNav, { trafficWorkflowPath } from '../components/TrafficWorkflowNav'
import ScientistTrafficTarget from './ScientistTrafficTarget'
import './ScientistTrafficTemporalPage.css'

const CONFIGURATIONS = [[30, 'A1', '30 giây'], [60, 'A2', '1 phút'], [120, 'A3', '2 phút']]
import { duration, number, SampleDetail, timeLabel } from './TrafficLagSampleDetail'

export default function ScientistFixedInputStepsPage({ target = false }) {
  const { datasetId, fileId, jobId } = useParams()
  const base = `/scientist/datasets/${datasetId}/files/${fileId}/traffic-temporal/${jobId}`
  return <FixedStepsWorkspace key={`${base}:${target}`} {...{ datasetId, fileId, jobId, base, target }} />
}

function FixedStepsWorkspace({ datasetId, fileId, jobId, base, target }) {
  const { state } = useLocation()
  const [query] = useSearchParams()
  const stage = target ? query.get('stage') : null
  const { source, report, error, busy, execute, clear } = useFixedInputSteps(datasetId, fileId, jobId)
  const [steps, setSteps] = useState(query.get('input_steps') || '')
  const [width, setWidth] = useState(30)
  const [sessionId, setSessionId] = useState(state?.sessionId || '')
  const [selected, setSelected] = useState(null)
  const count = Number(steps)
  const validSteps = /^\d+$/.test(steps) && Number.isSafeInteger(count) && count > 0
  const config = report?.configurations.find(item => item.resolution === width)
  const session = config?.sessions.find(item => item.id === sessionId) ?? config?.sessions[0]
  const samples = session?.samples
  const sample = samples?.find(row => row.origin === selected)
  const run = (action) => { setSelected(null); execute(action, count) }
  const changeSteps = (value) => { setSteps(value); setSelected(null); clear() }
  return <div className="sci-page sci-training-page">
    <ScientistBackLink to={trafficWorkflowPath(base, query, target ? 'input' : 'temporal')}>
      {target ? 'Quay lại đặc trưng đầu vào' : 'Quay lại kết quả tổng hợp'}
    </ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Layers3 size={25} aria-hidden="true" /></div>
      <div className="sci-training-hero__text"><h1>{stage === 'sync' ? 'Đồng bộ dữ liệu thực nghiệm'
        : stage === 'split' ? 'Chia dữ liệu' : stage === 'preprocess' ? 'Tiền xử lý dữ liệu'
          : stage === 'model' ? 'Cấu hình mô hình' : stage === 'tuning' ? 'Hiệu chỉnh siêu tham số'
            : stage === 'final-training' ? 'Huấn luyện mô hình cuối cùng' : stage === 'test-prediction' ? 'Dự báo trên tập Test'
              : stage === 'model-evaluation' ? 'Đánh giá hiệu suất dự báo' : stage === 'research-comparison' ? 'So sánh kết quả nghiên cứu'
          : target ? 'Xây dựng giá trị cần dự báo' : 'Xây dựng đặc trưng đầu vào'}</h1>
        <p>{source?.dataset_label ?? 'Thực nghiệm lưu lượng'} · Fixed Input Steps · Bước trượt 30 giây</p></div>
    </header>
    <TrafficWorkflowNav base={base} active={target ? stage || 'target' : 'input'}
      inputSaved={Boolean(source?.saved_steps.includes(Number(query.get('input_steps'))))} />
    {busy && <p role="status" className="sci-state">{busy === 'load' ? 'Đang tải dữ liệu tổng hợp đã lưu…' : 'Đang xử lý…'}</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {source && (target ? <ScientistTrafficTarget
      {...{ datasetId, fileId, jobId, source, count }} sync={query.get('stage') === 'sync'} /> : <>
      <section className="admin-card"><div className="sci-card-body sci-temporal-config">
        <h2>Cấu hình Input Steps</h2>
        <p>Dùng cùng số bước cho A1, A2 và A3. Mỗi Lag lấy lưu lượng quy đổi (xe/phút) trước mốc dự báo.</p>
        <div className="sci-fixed-controls">
          <label>Input Steps <input className="admin-input" type="number" step="1" min="1" value={steps}
            disabled={Boolean(busy)} onChange={event => changeSteps(event.target.value)} /></label>
          {source.saved_steps.length > 0 && <label>Bộ đặc trưng đã lưu <select className="sci-dataset-select" value=""
            disabled={Boolean(busy)} onChange={event => { if (event.target.value) {
              const value = event.target.value
              changeSteps(value)
              execute('saved', Number(value))
            } }}>
            <option value="">Chọn để mở</option>
            {source.saved_steps.map(value => <option key={value} value={value}>{value} Input Steps</option>)}
          </select></label>}
        </div>
        {steps && !validSteps && <p role="alert">Input Steps phải là số nguyên dương.</p>}
        <div className="sci-temporal-config__actions">
          <button type="button" className="btn-secondary" disabled={!validSteps || Boolean(busy)} onClick={() => run('validate')}>Kiểm tra cấu hình</button>
          <button type="button" className="sci-training-button" disabled={!validSteps || Boolean(busy)} onClick={() => run('run')}>Xây dựng đặc trưng</button>
          <button type="button" className="btn-secondary" disabled={!samples || !report?.configurations.some(row => row.sample_count) || report.saved || Boolean(busy)}
            onClick={() => execute('save', count)}>{report?.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
        </div>
        <div className="sci-table-wrap"><table className="sci-table">
          <thead><tr>{['Cấu hình', 'Resolution', 'Input Steps', 'Input History', 'Số đặc trưng', 'Số mẫu hợp lệ'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{CONFIGURATIONS.map(([resolution, code, label]) => <tr key={resolution}>
            <th scope="row">{code}</th><td>{label}</td><td>{validSteps ? number.format(count) : '—'}</td>
            <td>{validSteps ? duration(resolution * count) : '—'}</td><td>{validSteps ? number.format(count) : '—'}</td>
            <td>{report ? number.format(report.configurations.find(row => row.resolution === resolution).sample_count) : '—'}</td>
          </tr>)}</tbody>
        </table></div>
        {report && <p role="status"><strong>{number.format(report.common_count)} mốc hợp lệ chung</strong> theo phiên và thời điểm dự báo. Mẫu riêng của từng cấu hình vẫn được giữ.</p>}
      </div></section>
      {report && <section className="admin-card"><div className="sci-card-body sci-temporal-config">
        <h2>{samples ? 'Dữ liệu đặc trưng' : 'Kiểm tra dữ liệu theo phiên'}</h2>
        <div className="sci-fixed-filter">
          <div className="sci-fixed-filter__field">
            <span id="fixed-resolution-label">Độ phân giải</span>
            <div className="sci-fixed-filter__options" role="group" aria-labelledby="fixed-resolution-label">
            {CONFIGURATIONS.map(([resolution, code, label]) => <button key={resolution} type="button" aria-pressed={width === resolution}
              onClick={() => { setWidth(resolution); setSelected(null) }}><strong>{code}</strong><span>{label}</span></button>)}
            </div>
          </div>
          <label className="sci-fixed-filter__field">Phiên ghi <select className="sci-dataset-select" value={session?.id ?? ''}
            onChange={event => { setSessionId(event.target.value); setSelected(null) }}>
            {config.sessions.map(row => <option key={row.id} value={row.id}>{row.filename}</option>)}
          </select></label>
          {session && <output className="sci-fixed-filter__count">{number.format(session.sample_count)} mẫu hợp lệ</output>}
        </div>
        {session && !session.sample_count && <p role="status">{session.longest_history >= config.input_history
          ? 'Các cửa sổ đủ lịch sử có lượt xe chưa được xác nhận trước mốc dự báo.'
          : session.longest_history
            ? `Phiên này chỉ có tối đa ${duration(session.longest_history)} lịch sử liên tiếp; cấu hình cần ${duration(config.input_history)}.`
          : 'Phiên này không có cửa sổ tổng hợp hợp lệ ở độ phân giải đang chọn.'}</p>}
        {!!samples?.length && <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
          <thead><tr>{['STT', 'Thời điểm dự báo', 'Bắt đầu Input History', 'Kết thúc Input History',
            ...samples[0].lags.map((_, index) => `Lag ${index + 1}`)].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{samples.map((row, index) => <tr key={row.origin} data-selected={row.origin === selected}>
            <td>{index + 1}</td><td><button className="sci-fixed-origin" type="button" aria-pressed={row.origin === selected}
              onClick={() => setSelected(row.origin)}>{timeLabel(row.origin, source?.time_zone)}</button></td><td>{timeLabel(row.start, source?.time_zone)}</td>
            <td>{timeLabel(row.origin, source?.time_zone)}</td>{row.lags.map((value, lag) => <td key={lag}>{number.format(value)}</td>)}
          </tr>)}</tbody>
        </table></div>}
        {!!samples?.length && !sample && <p>Chọn một thời điểm dự báo trong bảng để xem các cửa sổ Lag.</p>}
        {sample && <SampleDetail timeZone={source?.time_zone} sample={sample} config={config} steps={count} />}
      </div></section>}
      {report?.saved && samples && <div className="validation-actions">
        <Link className="sci-training-button" to={trafficWorkflowPath(base, Number(query.get('input_steps')) === count
          ? query : { input_steps: count }, 'target')}>Xây dựng giá trị cần dự báo <ArrowRight size={16} /></Link>
      </div>}
    </>)}
  </div>
}
