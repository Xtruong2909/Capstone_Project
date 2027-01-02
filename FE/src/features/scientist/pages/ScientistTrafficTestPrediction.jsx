import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTrafficTestPrediction } from '../../../hooks/useTrafficTestPrediction'
import { duration } from './TrafficLagSampleDetail'

const MODELS = { rf: 'Random Forest', xgb: 'XGBoost', lgbm: 'LightGBM', ha: 'Historical Average', per: 'Persistence' }
const STATES = { predicted: 'Dự báo hợp lệ', history: 'Khớp khung giờ', fallback: 'Dùng trung bình dự phòng',
  observed: 'Đủ quan sát', missing_history: 'Thiếu lịch sử và giá trị dự phòng', missing_observation: 'Thiếu quan sát hợp lệ' }
const metric = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const fmt = value => value == null ? '—' : metric.format(value)
const describe = row => `${MODELS[row.model]} · ${row.resolution ? duration(row.resolution) : 'Dùng chung'} · Horizon ${duration(row.horizon)}`

export default function ScientistTrafficTestPrediction({ datasetId, fileId, jobId, targetId, splitId, method }) {
  const [query] = useSearchParams()
  const [session, setSession] = useState('')
  const { source, choice, result, busy, error, ready, batch, execute, executeAll, choose } = useTrafficTestPrediction(
    datasetId, fileId, jobId, targetId, splitId, method, query.get('model_config'), query.get('run_id'), query.get('final_id'),
  )
  const back = new URLSearchParams(query)
  back.set('stage', 'final-training')
  const evaluation = new URLSearchParams(query)
  evaluation.set('stage', 'model-evaluation')
  const selected = source?.choices.find(row => row.id === choice)
  const clock = new Intl.DateTimeFormat('vi-VN', { timeZone: source?.config?.time_zone ?? 'Europe/Athens', dateStyle: 'short', timeStyle: 'medium' })
  const sessions = result?.rows ? [...new Set(result.rows.map(row => row.session_id))] : []
  const rows = result?.rows?.filter(row => !session || row.session_id === session)

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={`?${back}`}>Quay lại huấn luyện cuối</Link>
    {!ready && <p role="status">Hãy lưu bộ kết quả huấn luyện cuối trước khi dự báo.</p>}
    {busy && !batch?.current && <p role="status">{source ? 'Đang xử lý dữ liệu Test…' : 'Đang tải bộ Test đã lưu…'}</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {source && <>
      <h2>Tập Test độc lập</h2>
      <p>{source.config.dataset_label ?? 'pNEUMA'} ? · {source.config.input_steps} Input Steps · Target Window {duration(source.config.window)} · Stride {duration(source.config.stride)}</p>
      <p><strong>Ngày Test:</strong> {source.test_dates.join(', ')}</p>
      <div className="sci-fixed-filter">
        <label className="sci-fixed-filter__field">Mô hình và Horizon <select className="sci-dataset-select" value={choice}
          disabled={busy} onChange={event => { choose(event.target.value); setSession('') }}>
          <option value="">Chọn tổ hợp</option>
          {source.choices.map(row => <option key={row.id} value={row.id}>
            {describe(row)}
            {row.saved ? ' · Đã lưu' : ''}
          </option>)}
        </select></label>
        {selected?.history && <span>Input History: {duration(selected.history)}</span>}
      </div>
      <div className="sci-temporal-config__actions">
        <button type="button" className="sci-training-button" disabled={!selected || busy || selected.saved}
          onClick={() => execute(true)}>Dự báo trên tập Test</button>
        <button type="button" className="btn-secondary" disabled={busy || source.choices.every(row => row.saved)}
          onClick={executeAll}>Dự báo tất cả</button>
        <button type="button" className="btn-secondary" disabled={!selected?.saved || busy}
          onClick={() => execute(false)}>Xem kết quả đã lưu</button>
      </div>
      {batch && <>
        <p role="status">{fmt(batch.completed)}/{fmt(batch.total)} tổ hợp đã lưu.
          {batch.current ? ` Đang chạy: ${describe(batch.current)}.` : ' Đã kết thúc lượt dự báo.'}</p>
        {batch.failures.length > 0 && <ul role="alert">{batch.failures.map(({ row, message }) =>
          <li key={row.id}>{describe(row)}: {message}</li>)}</ul>}
      </>}
    </>}
    {rows && <>
      <h3>Kết quả dự báo đã lưu</h3>
      <p>{fmt(result.rows.length - result.missing)}/{fmt(result.rows.length)} mẫu có dự báo · {fmt(result.seconds)} giây</p>
      {result.fallback > 0 && <p>{fmt(result.fallback)} mẫu dùng trung bình dự phòng từ Final Train.</p>}
      {result.missing > 0 && <p role="alert">{fmt(result.missing)} mẫu không thể dự báo. Xem nguyên nhân ở cột Trạng thái; các mẫu này không được điền 0.</p>}
      <div className="sci-fixed-filter"><label className="sci-fixed-filter__field">Phiên ghi <select className="sci-dataset-select" value={session}
        onChange={event => setSession(event.target.value)}>
        <option value="">Tất cả phiên</option>
        {sessions.map(id => <option key={id}>{id}</option>)}
      </select></label></div>
      <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
        <thead><tr>{['STT', 'Phiên ghi', 'Thời điểm dự báo', 'Bắt đầu Target', 'Kết thúc Target', 'Thực tế (xe/phút)',
          'Dự báo (xe/phút)', 'Trạng thái'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => <tr key={`${row.session_id}-${row.origin}`}>
          <td>{index + 1}</td><td>{row.session_id}</td><td>{clock.format(new Date(row.prediction_time))}</td>
          <td>{clock.format(new Date(row.target_start))}</td><td>{clock.format(new Date(row.target_end))}</td>
          <td>{fmt(row.actual)}</td><td>{fmt(row.predicted)}</td><td>{STATES[row.status]}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
    {source?.choices.some(row => row.saved) && <div>
      <Link className="sci-training-button" to={`?${evaluation}`}>Đánh giá hiệu suất dự báo</Link>
    </div>}
  </div></section>
}
