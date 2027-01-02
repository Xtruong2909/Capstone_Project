import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTrafficEvaluation } from '../../../hooks/useTrafficEvaluation'
import { duration } from './TrafficLagSampleDetail'
import { BASELINES, EVAL_MODELS, HorizonChart, PredictionChart, ResolutionChart } from './TrafficEvaluationCharts'

const LABELS = { summary: 'Tổng hợp', resolution: 'Độ phân giải', horizon: 'Forecast Horizon',
  baseline: 'So với Baseline', errors: 'Chi tiết sai số', series: 'Thực tế và dự báo' }
const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const fmt = value => value == null ? '—' : number.format(value)
const percent = value => value == null ? 'N/A' : `${fmt(value)}%`

function Table({ headings, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headings.map(heading => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

function Select({ label, value, change, options, empty }) {
  return <label className="sci-fixed-filter__field">{label}
    <select className="sci-dataset-select" value={value} onChange={event => change(event.target.value)}>
      {empty && <option value="">{empty}</option>}
      {options.map(([key, text]) => <option value={key} key={key}>{text}</option>)}
    </select>
  </label>
}

export default function ScientistTrafficModelEvaluation({ datasetId, fileId, jobId, targetId, splitId, method }) {
  const [query] = useSearchParams()
  const research = query.get('stage') === 'research-comparison'
  const { data, busy, error, ready, run } = useTrafficEvaluation(datasetId, fileId, jobId, targetId, splitId, method,
    query.get('model_config'), query.get('run_id'), query.get('final_id'))
  const [tab, setTab] = useState(research ? 'resolution' : 'summary')
  const [model, setModel] = useState('')
  const [resolution, setResolution] = useState('')
  const [horizon, setHorizon] = useState('')
  const [session, setSession] = useState('')
  const [metric, setMetric] = useState('rmse')
  const [detailChoice, setDetailChoice] = useState('')
  const config = data?.config
  const clock = new Intl.DateTimeFormat('vi-VN', { timeZone: config?.time_zone ?? 'Europe/Athens', dateStyle: 'short', timeStyle: 'medium' })
  const metrics = data?.results ?? []
  const models = Object.entries(EVAL_MODELS).filter(([key]) => data?.choices.some(row => row.model === key))
  const widths = config?.inputs.map(row => row.resolution) ?? []
  const horizons = config?.horizons ?? []
  const selectedWidth = Number(resolution) || widths[0]
  const selectedHorizon = Number(horizon) || horizons[0]
  const horizonRows = metrics.filter(row => row.horizon === selectedHorizon)
  const widthRows = metrics.filter(row => row.resolution === selectedWidth || row.resolution == null)
  const selected = metrics.find(row => row.id === detailChoice) ?? metrics[0]
  const sessionIds = [...new Set(metrics.flatMap(row => Object.keys(row.sessions)))].sort()
  const actualRows = widthRows.filter(row => row.horizon === selectedHorizon)
  const actualSessions = [...new Set(actualRows.flatMap(row => Object.keys(row.sessions)))].sort()
  const fair = data?.comparison?.fairness[selectedHorizon]
  const modelRanks = data?.comparison?.model_ranking.find(row => row.horizon === selectedHorizon && row.resolution === selectedWidth)?.ranks
  const resolutionRanks = data?.comparison?.resolution_ranking.filter(row => row.horizon === selectedHorizon) ?? []
  const go = stage => `?${new URLSearchParams({ ...Object.fromEntries(query), stage })}`
  const modelFilter = <Select label="Mô hình" value={model} change={setModel} options={models} empty="Tất cả" />
  const horizonFilter = <Select label="Forecast Horizon" value={selectedHorizon} change={setHorizon} options={horizons.map(h => [h, duration(h)])} />
  const widthFilter = <Select label="Input Resolution" value={selectedWidth} change={setResolution} options={widths.map(w => [w, duration(w)])} />
  const metricFilter = <Select label="Chỉ số biểu đồ" value={metric} change={setMetric} options={[[ 'mae', 'MAE' ], [ 'rmse', 'RMSE' ]]} />
  const canEvaluate = data?.choices.some(row => row.saved)

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={go(research ? 'model-evaluation' : 'test-prediction')}>{research ? 'Quay lại đánh giá' : 'Quay lại dự báo Test'}</Link>
    {!ready && <p role="status">Hãy lưu kết quả dự báo Test trước khi đánh giá.</p>}
    {busy && <p role="status">Đang xử lý kết quả dự báo…</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {config && <>
      <h2>Thí nghiệm trên tập Test</h2>
      <p>{config.dataset_label ?? 'pNEUMA'} ? · {config.dataset_id} · Fixed Input Steps ({config.input_steps} bước) · Target Window {duration(config.window)} · Stride {duration(config.stride)}</p>
      <p><strong>Ngày Test:</strong> {data.test_dates.join(', ')} · Độ phân giải: {widths.map(duration).join(', ')} · Horizon: {horizons.map(duration).join(', ')}</p>
      <p>{models.map(([, name]) => name).join(', ')} · {data.choices.filter(row => row.saved).length}/{data.choices.length} tổ hợp đã có dự báo.</p>
      {!research && <div className="sci-temporal-config__actions">
        <button type="button" className="btn-secondary" onClick={() => run('validate')} disabled={busy || !canEvaluate}>Kiểm tra kết quả dự báo</button>
        <button type="button" className="sci-training-button" onClick={() => run('run')}
          disabled={busy || !data.validation || !canEvaluate}>Đánh giá hiệu suất</button>
        <button type="button" className="btn-secondary" onClick={() => run('save')}
          disabled={busy || data.saved || !metrics.some(row => row.samples)}>{data.saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
      </div>}
      {data.validation && !data.validation.length && <p role="status">Đã đối chiếu khóa mẫu, Actual và cửa sổ Target của mọi tổ hợp.</p>}
      {data.validation?.length > 0 && <details><summary>Cảnh báo kiểm tra dữ liệu ({data.validation.length})</summary>
        <ul>{data.validation.map((row, i) => <li key={i}>{row.id}: {row.reason}</li>)}</ul></details>}
    </>}
    {!!metrics.length && <>
      <div className="sci-fixed-filter__options" role="group" aria-label="Nội dung đánh giá">
        {Object.entries(LABELS).map(([key, label]) => <button key={key} type="button" aria-pressed={tab === key}
          onClick={() => { setTab(key); setSession('') }}>{label}</button>)}
      </div>
      {tab === 'summary' && <>
        <div className="sci-fixed-filter">{modelFilter}
          <Select label="Input Resolution" value={resolution} change={setResolution} options={[['shared', 'Baseline dùng chung'],
            ...widths.map(w => [w, duration(w)])]} empty="Tất cả" />
          <Select label="Forecast Horizon" value={horizon} change={setHorizon} options={horizons.map(h => [h, duration(h)])} empty="Tất cả" />
          <Select label="Phiên ghi" value={session} change={setSession} options={sessionIds.map(id => [id, id])} empty="Toàn bộ Test" />
        </div>
        <Table headings={['Mô hình', 'Input Resolution', 'Input History', 'Forecast Horizon', 'Mẫu Test', 'MAE (xe/phút)', 'RMSE (xe/phút)']}>
          {metrics.filter(row => (!model || row.model === model) && (!resolution || (resolution === 'shared' ? row.resolution == null
            : row.resolution === Number(resolution))) && (!horizon || row.horizon === Number(horizon))).map(row => {
            const score = session ? row.sessions[session] : row
            return score && <tr key={row.id}><td>{EVAL_MODELS[row.model]}</td><td>{row.resolution ? duration(row.resolution) : 'Dùng chung'}</td>
              <td>{row.history ? duration(row.history) : '—'}</td><td>{duration(row.horizon)}</td><td>{fmt(score.samples)}</td>
              <td>{fmt(score.mae)}</td><td>{fmt(score.rmse)}</td></tr>
          })}
        </Table>
      </>}
      {tab === 'resolution' && <>
        <div className="sci-fixed-filter">{horizonFilter}{metricFilter}{widthFilter}</div>
        {!fair && <p role="alert">Các kết quả ở Horizon này không có cùng tập mẫu Test hợp lệ hoặc chưa đủ dữ liệu. Không xếp hạng chung hay nhân bản Baseline sang các độ phân giải.</p>}
        <Table headings={['Mô hình', ...['MAE', 'RMSE'].flatMap(name => widths.map(w => `${name} · ${duration(w)}`))]}>
          {models.map(([id, name]) => {
            const values = widths.map(w => horizonRows.find(row => row.model === id && (row.resolution === w || fair && row.resolution == null)))
            return <tr key={id}><th scope="row">{name}</th>{['mae', 'rmse'].flatMap(key => {
              const best = Math.min(...values.flatMap(row => row?.[key] == null ? [] : [row[key]]))
              return values.map((row, index) => <td key={`${key}-${index}`}>{fair && !BASELINES.includes(id) && row?.[key] === best
                ? <strong>{fmt(row[key])}</strong> : fmt(row?.[key])}</td>)
            })}</tr>
          })}
        </Table>
        <ResolutionChart rows={horizonRows} widths={widths} metric={metric} fair={fair} />
        {fair && <>
          <h3>Xếp hạng mô hình ở độ phân giải đã chọn</h3>
          <Table headings={['Mô hình', 'Hạng', 'MAE', 'RMSE']}>
          {modelRanks?.map(row => <tr key={row.id}><td>{EVAL_MODELS[metrics.find(item => item.id === row.id)?.model]}</td>
            <td>{row.rank}</td><td>{fmt(row.mae)}</td><td>{fmt(row.rmse)}</td></tr>)}
          </Table>
          <h3>Xếp hạng độ phân giải trong từng mô hình</h3>
          <Table headings={['Mô hình', 'Độ phân giải', 'Hạng', 'MAE', 'RMSE']}>
            {resolutionRanks.flatMap(group => group.ranks.map(row => <tr key={row.id}><td>{EVAL_MODELS[group.model]}</td>
              <td>{duration(metrics.find(item => item.id === row.id).resolution)}</td>
              <td>{row.rank}</td><td>{fmt(row.mae)}</td><td>{fmt(row.rmse)}</td></tr>))}
          </Table>
        </>}
      </>}
      {tab === 'horizon' && <>
        <div className="sci-fixed-filter">{widthFilter}{metricFilter}</div>
        {!data.comparison.same_across_horizons && <p role="status">Các Horizon dùng tập mẫu Test khác nhau. Không quy chênh lệch sai số chỉ cho độ dài Horizon.</p>}
        <Table headings={['Mô hình', ...['Mẫu Test', 'MAE', 'RMSE'].flatMap(name => horizons.map(h => `${name} · ${duration(h)}`))]}>
          {models.map(([id, name]) => <tr key={id}><th scope="row">{name}</th>
            {['samples', 'mae', 'rmse'].flatMap(key => horizons.map(h => <td key={`${key}-${h}`}>
              {fmt(widthRows.find(row => row.model === id && row.horizon === h)?.[key])}
            </td>))}</tr>)}
        </Table>
        <HorizonChart rows={widthRows} horizons={horizons} metric={metric} />
      </>}
      {tab === 'baseline' && <>
        {BASELINES.some(id => !metrics.some(row => row.model === id)) && <div className="sci-state" role="status">
          {BASELINES.filter(id => !metrics.some(row => row.model === id)).map(id => <p key={id}>
            <strong>{EVAL_MODELS[id]}:</strong>{' '}
            {data.choices.some(row => row.model === id && row.saved)
              ? 'Dự báo đã lưu nhưng chưa qua kiểm tra. Xem mục Cảnh báo kiểm tra dữ liệu.'
              : data.choices.some(row => row.model === id)
                ? <>Chưa có dự báo Test. <Link to={go('test-prediction')}>Quay lại dự báo Test</Link>.</>
                : <>Không có Baseline này trong bộ huấn luyện cuối đã lưu. <Link to={go('final-training')}>Mở bước huấn luyện cuối</Link> để chuẩn bị Baseline rồi lưu lại.</>}
          </p>)}
        </div>}
        <p>Thiếu Baseline, sai số Baseline bằng 0 hoặc tập mẫu hợp lệ không khớp thì không tính được tỷ lệ cải thiện.</p>
        <Table headings={['Mô hình', 'Độ phân giải', 'Horizon', 'MAE vs HA', 'MAE vs PER', 'RMSE vs HA', 'RMSE vs PER']}>
          {data.comparison.improvements.map(row => <tr key={row.id}><td>{EVAL_MODELS[row.model]}</td><td>{duration(row.resolution)}</td>
            <td>{duration(row.horizon)}</td><td>{percent(row.mae_ha)}</td><td>{percent(row.mae_per)}</td>
            <td>{percent(row.rmse_ha)}</td><td>{percent(row.rmse_per)}</td></tr>)}
        </Table>
      </>}
      {tab === 'errors' && <>
        <div className="sci-fixed-filter">
          <Select label="Mô hình · Độ phân giải · Horizon" value={selected.id} change={value => { setDetailChoice(value); setSession('') }}
            options={metrics.map(row => [row.id, `${EVAL_MODELS[row.model]} · ${row.resolution ? duration(row.resolution) : 'Dùng chung'} · ${duration(row.horizon)}`])} />
          <Select label="Phiên ghi" value={session} change={setSession} options={Object.keys(selected.sessions).map(id => [id, id])} empty="Toàn bộ Test" />
        </div>
        <Table headings={['STT', 'Thời điểm dự báo', 'Actual', 'Predicted', 'Error', 'Absolute Error', 'Squared Error']}>
          {selected.errors.filter(row => !session || row.session_id === session).map((row, i) => <tr key={`${row.session_id}-${row.origin}`}>
            <td>{i + 1}</td><td>{clock.format(new Date(row.prediction_time))}</td><td>{fmt(row.actual)}</td><td>{fmt(row.predicted)}</td>
            <td>{fmt(row.error)}</td><td>{fmt(row.absolute_error)}</td><td>{fmt(row.squared_error)}</td></tr>)}
        </Table>
      </>}
      {tab === 'series' && <>
        <div className="sci-fixed-filter">{widthFilter}{horizonFilter}
          <Select label="Phiên ghi" value={actualSessions.includes(session) ? session : actualSessions[0]} change={setSession}
            options={actualSessions.map(id => [id, id])} />
        </div>
        <PredictionChart timeZone={config.time_zone} rows={actualRows} session={actualSessions.includes(session) ? session : actualSessions[0]} stride={config.stride} />
      </>}
      {!research && data.saved && <div><Link className="sci-training-button" to={go('research-comparison')}>So sánh kết quả nghiên cứu</Link></div>}
    </>}
  </div></section>
}
