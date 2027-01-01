import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ChartNoAxesCombined } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { activeRun, useExperimentPreview, useMayflyExperiment } from '../../../hooks/useMayflyExperiment'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import {
  ARIMA_FIELDS, defaultConfiguration, EVALUATION_METRICS, FOREST_NAMES, METRICS, STAGES,
} from '../utils/mayflyExperimentSettings'
import '../components/MayflyAssessment.css'
import './MayflyTemporalAggregationPage.css'
import './MayflyNormalizationPage.css'
import './MayflyExperimentPage.css'

const labels = {
  queued: 'Đang chờ', running: 'Đang chạy', stopping: 'Đang dừng', stopped: 'Đã dừng',
  completed: 'Hoàn thành', failed: 'Lỗi', interrupted: 'Gián đoạn',
}
const format = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 }).format
const display = value => value == null ? '—' : typeof value === 'number' ? format(value) : String(value)
const modelColors = ['#2563eb', '#047857', '#be185d', '#b45309', '#7c3aed', '#0e7490']

function Table({ headers, rows }) {
  return <div className="mayfly-assessment__table"><table>
    <thead><tr>{headers.map(item => <th key={item}>{item}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, column) =>
      <td key={headers[column]}>{display(cell)}</td>)}</tr>)}</tbody>
  </table></div>
}

function Select({ label, value, options, onChange }) {
  return <label>{label}<select value={value} onChange={event => onChange(event.target.value)}>
    {options.map(([id, text]) => <option value={id} key={id}>{text}</option>)}
  </select></label>
}

function DateRange({ value, change }) {
  return <>
    <label>Bắt đầu<input type="datetime-local" step="30" value={value.start} onChange={event => change({ start: event.target.value })} /></label>
    <label>Kết thúc<input type="datetime-local" step="30" value={value.end} onChange={event => change({ end: event.target.value })} /></label>
  </>
}

function RunSelector({ label, stage, value, history, onChange }) {
  return <Select label={label} value={value} onChange={onChange} options={[
    ['', 'Chọn kết quả đã xác nhận'], ...history.filter(item => item.stage === stage && item.confirmed)
      .map(item => [item.id, item.created_at.replace('T', ' ').slice(0, 19) + ' · ' + item.id.slice(0, 8)]),
  ]} />
}

function HistoricalFields({ config, change }) {
  return <div className="mayfly-temporal__filters">
    <DateRange value={config} change={change} />
    <label>Khung giờ (phút)<input type="number" min="1" max="1440" value={config.slot_minutes}
      onChange={event => change({ slot_minutes: Number(event.target.value) })} /></label>
    <Select label="Nhóm ngày" value={config.grouping} onChange={grouping => change({ grouping })}
      options={[[ 'all', 'Không phân nhóm'], ['weekday_weekend', 'Ngày thường / cuối tuần'], ['day_of_week', 'Từng thứ']]} />
    <Select label="Thiếu khung giờ" value={config.missing} onChange={missing => change({ missing })}
      options={[[ 'exclude', 'Loại khỏi tập chung'], ['train_mean', 'Dùng trung bình Train']]} />
  </div>
}

const arimaOptions = {
  resolution: [[30, '30 giây'], [300, '5 phút']],
  trend: [['n', 'Không'], ['c', 'Hằng'], ['t', 'Tuyến tính'], ['ct', 'Hằng + tuyến tính']],
  transform: [['sqrt', 'Căn bậc hai'], ['none', 'Giữ nguyên']],
  strategy: [['recursive_sum', 'Tổng 10 bước'], ['direct_5min', 'Trực tiếp 5 phút']],
  update: [['filter_only', 'Cập nhật trạng thái, không fit lại']],
  enforce_stationarity: [[true, 'Bật'], [false, 'Tắt']],
  enforce_invertibility: [[true, 'Bật'], [false, 'Tắt']],
}

function ArimaFields({ config, change }) {
  return <div className="mayfly-assessment__table mayfly-arima-fields"><table>
      <thead><tr>{['Tham số', 'Ý nghĩa', 'Giá trị chọn'].map(item => <th key={item} scope="col">{item}</th>)}</tr></thead>
      <tbody>{ARIMA_FIELDS.map(([key, meaning]) => <tr key={key}>
        <td>{key}</td><td>{meaning}</td><td>
          {arimaOptions[key] ? <select aria-label={key} value={String(config[key])} onChange={event => {
            const value = arimaOptions[key].find(([option]) => String(option) === event.target.value)?.[0]
            change({ [key]: value })
          }}>{arimaOptions[key].map(([value, label]) => <option key={String(value)} value={String(value)}>{label}</option>)}</select>
            : <input aria-label={key} type="number" step={key === 'history_hours' ? 'any' : '1'} value={config[key]}
              onChange={event => change({ [key]: event.target.value === '' ? '' : Number(event.target.value) })} />}
        </td>
      </tr>)}</tbody>
    </table></div>
}

function ForecastFields({ config, change, history, forests }) {
  function chooseForest(key, id) {
    const next = { ...config.forests }
    if (id) next[key] = id
    else delete next[key]
    change({ forests: next })
  }
  return <>
    <div className="mayfly-temporal__filters">
      <RunSelector label="Historical Average" stage="ha" history={history} value={config.ha_id} onChange={ha_id => change({ ha_id })} />
      <RunSelector label="ARIMA" stage="arima" history={history} value={config.arima_id} onChange={arima_id => change({ arima_id })} />
      <DateRange value={config} change={change} />
    </div>
    <div className="mayfly-temporal__pagination">
      <label><input type="checkbox" checked={config.include_ha} onChange={event => change({ include_ha: event.target.checked })} /> Dự báo HA</label>
      <label><input type="checkbox" checked={config.include_arima} onChange={event => change({ include_arima: event.target.checked })} /> Dự báo ARIMA</label>
    </div>
    <div className="mayfly-temporal__filters">
      {Object.entries(FOREST_NAMES).map(([key, label]) => <Select key={key} label={label} value={config.forests[key] || ''}
        onChange={id => chooseForest(key, id)} options={[
          ['', 'Không dùng'], ...forests.filter(run => run.models[key]?.saved)
            .map(run => [run.id, run.name + ' · ' + run.id.slice(0, 8)]),
        ]} />)}
    </div>
  </>
}

function EvaluationFields({ config, change, history }) {
  function choose(metric, checked) {
    change({ metrics: checked ? [...config.metrics, metric] : config.metrics.filter(item => item !== metric) })
  }
  return <>
    <div className="mayfly-temporal__filters">
      <RunSelector label="Lượt dự báo" stage="forecast" history={history} value={config.forecast_id} onChange={forecast_id => change({ forecast_id })} />
    </div>
    <div className="mayfly-temporal__pagination">
      {EVALUATION_METRICS.map(key => <label key={key}><input type="checkbox" checked={config.metrics.includes(key)}
        onChange={event => choose(key, event.target.checked)} /> {METRICS[key]}</label>)}
    </div>
  </>
}

function PredictionCounts({ output }) {
  return <p>Mốc Target trong phạm vi: {format(output.initial)} · Mốc tương thích chung: {format(output.eligible)}
    {output.rows != null && ' · Dự báo hợp lệ chung: ' + format(output.rows)}</p>
}

function LinePlot({ data, x, series }) {
  return <ResponsiveContainer width="100%" height={265}>
    <LineChart data={data}><CartesianGrid strokeDasharray="3 3" />
      <XAxis dataKey={x} minTickGap={35} tickFormatter={value => x === 'Timestamp' ? String(value).replace('T', ' ').slice(5, 16) : value} />
      <YAxis width={56} /><Tooltip /><Legend />
      {series.map((name, i) => <Line key={name} dataKey={name} stroke={modelColors[i % modelColors.length]} dot={false} isAnimationActive={false} />)}
    </LineChart>
  </ResponsiveContainer>
}

function ResultPreview({ api, report }) {
  const [offset, setOffset] = useState(0)
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [model, setModel] = useState('')
  const historical = report.stage === 'ha'
  const models = Object.keys(report.output.models || {})
  const selected = model || models[0]
  const { data, error } = useExperimentPreview(api, report.id, {
    offset, limit: 20, start, end, models: model ? [model] : [], chart_model: selected,
  })
  const update = setter => value => { setter(value); setOffset(0) }
  return <>
    {!historical && <div className="mayfly-temporal__filters">
      <DateRange value={{ start, end }} change={patch => {
        if ('start' in patch) update(setStart)(patch.start)
        if ('end' in patch) update(setEnd)(patch.end)
      }} />
      <Select label="Mô hình hiển thị" value={model} onChange={update(setModel)} options={[['', 'Tất cả'], ...models.map(name => [name, name])]} />
    </div>}
    {error ? <p role="alert">{error}</p> : !data ? <p role="status">Đang đọc kết quả…</p> : <>
      <Table headers={data.columns} rows={data.rows.map(row => data.columns.map(key => row[key]))} />
      <div className="mayfly-temporal__pagination">
        <button className="sci-action-chip" disabled={!offset} onClick={() => setOffset(offset - 20)}>Trước</button>
        <span>{data.total ? offset + 1 : 0}–{Math.min(data.total, offset + 20)} / {format(data.total)}</span>
        <button className="sci-action-chip" disabled={offset + 20 >= data.total} onClick={() => setOffset(offset + 20)}>Sau</button>
      </div>
    {data.total > 0 && (historical
        ? <div><h3>Volume trung bình theo giờ</h3>
          {[...new Set(data.chart.map(row => row.group))].map(group => {
            const grouping = report.configuration.grouping
            const label = grouping === 'all' ? 'Mọi ngày'
              : grouping === 'weekday_weekend' ? ['Ngày thường', 'Cuối tuần'][group]
                : ['Thứ hai', 'Thứ ba', 'Thứ tư', 'Thứ năm', 'Thứ sáu', 'Thứ bảy', 'Chủ nhật'][group]
            return <LinePlot key={group} x="slot"
              data={data.chart.filter(row => row.group === group).map(row => ({
                slot: String(Math.floor(row.minute / 60)).padStart(2, '0') + ':' + String(row.minute % 60).padStart(2, '0'),
                [label]: row.mean,
              }))} series={[label]} />
          })}</div>
        : <><h3>Actual và Predicted</h3><p>Biểu đồ hiển thị tối đa 500 mốc; bảng giữ toàn bộ các mốc phù hợp.</p>
          <LinePlot data={data.chart} x="Timestamp" series={data.columns.filter(name => name !== 'Timestamp')} />
          {report.stage === 'evaluation' && <><h3>Sai số theo thời gian · {selected}</h3>
            <LinePlot data={data.chart} x="Timestamp" series={['Error']} />
            <h3>Phân phối sai số · {selected}</h3>
            <ResponsiveContainer width="100%" height={235}><BarChart data={data.histogram.map(bin => ({
              ...bin, range: format(bin.lower) + ' – ' + format(bin.upper),
            }))}><XAxis dataKey="range" interval={3} /><YAxis /><Tooltip /><Bar dataKey="count" fill="#2563eb" /></BarChart></ResponsiveContainer></>}
        </>)}
    </>}
  </>
}

function EvaluationResults({ report, history }) {
  const [comparisonId, setComparisonId] = useState('')
  const { output, context } = report
  const candidates = history.filter(item => item.stage === 'evaluation' && item.confirmed && item.id !== report.id)
  const comparison = candidates.find(item => item.id === comparisonId)
  const names = Object.keys(output.scores)
  const rf = names.filter(name => name.startsWith('RF_'))
  const rfModels = rf.map(name => output.models[name])
  const different = field => new Set(rfModels.map(model => JSON.stringify(model[field]))).size > 1
  return <>
    <p>{format(output.rows)} mốc chung. MAPE không tính {format(output.zero_actual)} mẫu Actual = 0; không cộng epsilon. Các chỉ số còn lại giữ toàn bộ mẫu; hiển thị “—” nếu chỉ số không xác định.</p>
    <Table headers={['Mô hình', ...output.metrics.map(key => METRICS[key])]}
      rows={names.map(name => [name, ...output.metrics.map(key => output.scores[name][key])])} />
    {candidates.length > 0 && <div className="mayfly-temporal__filters">
      <Select label="Đối chiếu với lượt đánh giá đã xác nhận" value={comparisonId} onChange={setComparisonId}
        options={[[ '', 'Không đối chiếu'], ...candidates.map(item => [item.id, item.created_at.slice(0, 19) + ' · ' + item.id.slice(0, 8)])]} />
    </div>}
    {comparison && <>
      {comparison.output.prediction_id !== output.prediction_id && <p role="alert">Hai lượt dùng kết quả dự báo khác nhau ({format(output.rows)} và {format(comparison.output.rows)} mốc); không mặc định là cùng tập mẫu.</p>}
      <Table headers={['Mô hình · Chỉ số', 'Lượt hiện tại', 'Lượt đối chiếu']} rows={names.flatMap(name =>
        output.metrics.filter(key => Object.hasOwn(comparison.output.scores[name] || {}, key)).map(key =>
          [name + ' · ' + METRICS[key], output.scores[name][key], comparison.output.scores[name][key]]))} />
    </>}
    <div className="mayfly-experiment__charts">
      {output.metrics.map(key => <div key={key}><h3>{METRICS[key]}</h3><ResponsiveContainer width="100%" height={205}>
        <BarChart data={names.map(name => ({ name, value: output.scores[name][key] }))}>
          <XAxis dataKey="name" /><YAxis /><Tooltip /><Bar dataKey="value" fill="#2563eb" />
        </BarChart></ResponsiveContainer></div>)}
    </div>
    {rf.length > 0 && <><h3>So sánh Random Forest theo độ phân giải</h3>
      <Table headers={['Thuộc tính', ...rf]} rows={[
        ['Temporal Resolution', ...rfModels.map(model => model.resolution)],
        ['Input Steps', ...rfModels.map(model => model.steps)],
        ['Input History (phút)', ...rfModels.map(model => model.history_minutes)],
        ['Features', ...rfModels.map(model => model.features)],
        ['Forecast Horizon (phút)', ...rfModels.map(() => context.horizon)],
        ...output.metrics.map(key => [METRICS[key], ...rf.map(name => output.scores[name][key])]),
      ]} />
      {different('configuration') || different('parameter_types') ? <p role="alert">Các RF dùng siêu tham số khác nhau.</p> : null}
    </>}
  </>
}

function RunOutput({ report, history, api, request, busy, go, restore }) {
  const { groupId } = useParams()
  const output = report.output
  const modelWarnings = (output?.warnings ?? []).filter(message =>
    !message.startsWith('Setting the shape on a NumPy array has been deprecated'))
  const active = activeRun(report)
  const complete = report.status === 'completed'
  const next = STAGES[STAGES.findIndex(([key]) => key === report.stage) + 1]
  async function download() {
    const blob = await request(client => client.csv(report.id))
    if (!blob) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'mayfly-' + report.stage + '-' + report.id + '.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <section className="mayfly-assessment__card">
    <h2>Kết quả</h2>
    <p><strong>{labels[report.status]}</strong> · <code>{report.id}</code>
      {report.seconds != null && ' · ' + format(report.seconds) + ' giây'}</p>
    <p>Bắt đầu: {report.started_at || '—'} · Kết thúc: {report.ended_at || '—'}</p>
    {report.progress && <p role="status">{report.progress.label}{report.progress.count > 0 && ' · Đã thực hiện: ' + report.progress.count}</p>}
    {report.status === 'stopping' && <p>Hệ thống sẽ dừng tại điểm kiểm tra tiếp theo; có thể cần đợi phép tính hiện tại.</p>}
    {report.error && <p role="alert">{report.error}</p>}
    {complete && <>
      {report.stage === 'ha' && <p>{format(output.days)} ngày có dữ liệu · {format(output.rows)} mẫu Train hợp lệ · {format(output.slots)} khung giờ/nhóm.</p>}
      {report.stage === 'arima' && <>
        <p>ARIMA({report.configuration.p}, {report.configuration.d}, {report.configuration.q}) · {format(output.rows)} quan sát hợp lệ / {format(output.grid_rows)} mốc · {format(output.missing)} giá trị thiếu.
          {' '}{output.converged ? 'Đã hội tụ.' : 'Chưa hội tụ; không thể xác nhận để dự báo.'}</p>
        <p>Train: {output.start} → {output.end} · AIC {display(output.aic)} · BIC {display(output.bic)} · Log-likelihood {display(output.log_likelihood)}</p>
        <p>Đường dẫn mô hình trong kho kết quả: <code>{report.id}/{output.artifact}</code></p>
        <Table headers={['Hệ số', 'Ước lượng']} rows={Object.entries(output.parameters)} />
        {modelWarnings.length > 0 && <p role="alert">{modelWarnings.join(' · ')}</p>}
      </>}
      {report.stage === 'forecast' && <PredictionCounts output={output} />}
      {report.stage === 'evaluation' && <EvaluationResults key={report.id} report={report} history={history} />}
      {report.stage !== 'arima' && <ResultPreview key={report.id} api={api} report={report} />}
    </>}
    {report.stage !== 'arima' && report.stage !== 'evaluation' && <details><summary>Cấu hình, phiên bản dữ liệu và thư viện</summary>
      <p>Phiên bản B7: {report.context.normalization_id} · SHA-256: <code>{report.context.data_version}</code></p>
      <p>{Object.entries(report.versions).map(([name, version]) => name + ' ' + version).join(' · ')}</p>
      <pre>{JSON.stringify(report.configuration, null, 2)}</pre>
    </details>}
    <div className="mayfly-temporal__pagination">
      {active ? <button className="sci-action-chip" disabled={busy || report.status === 'stopping'}
        onClick={() => request(client => client.update(report.id, 'stop'), true)}>Dừng</button>
        : <button className="sci-action-chip" onClick={() => restore(report.configuration)}>Nạp cấu hình để chạy lại</button>}
      {complete && <>
        <button className="sci-action-chip" disabled={busy || report.saved}
          onClick={() => request(client => client.update(report.id, 'save'), true)}>{report.saved ? 'Đã lưu' : report.stage === 'evaluation' ? 'Lưu thí nghiệm' : report.stage === 'arima' ? 'Lưu mô hình' : 'Lưu kết quả'}</button>
        {report.stage === 'evaluation' && report.status === 'completed' &&
          <Link className="sci-action-chip" to={`/scientist/experiments/groups/${groupId}`}>Xem trong Thí nghiệm</Link>}
        <button className="sci-action-chip" disabled={busy || !report.saved || report.confirmed || report.stage === 'arima' && !output.converged}
          onClick={() => request(client => client.update(report.id, 'confirm'), true)}>{report.confirmed ? 'Đã xác nhận' : 'Xác nhận kết quả'}</button>
        {report.stage === 'forecast' &&
          <button className="sci-action-chip" disabled={busy || !report.saved} onClick={download}>Xuất CSV</button>}
        {next && <button className="sci-training-button" disabled={!report.confirmed} onClick={() => go(next[0], report.id)}>Tiếp tục: {next[1]}</button>}
      </>}
    </div>
  </section>
}

const stageNotes = {
  ha: 'Tạo bảng Volume trung bình chỉ từ Target Train của detector đã chọn.',
  arima: 'Fit ARIMA trên chuỗi Volume tiền xử lý, không dùng ma trận đặc trưng RF.',
  forecast: 'Dùng các mô hình đã lưu trên những mốc Test cùng hợp lệ.',
  evaluation: 'So sánh mô hình trên cùng mốc Test đã dự báo; không thay đổi cấu hình mô hình.',
}

function StageForm({ stage, inputs, backend, links, go, chooseLinks }) {
  const { context, history, forests } = inputs
  const { api, current, setCurrent, busy, error, request, active } = backend
  const [config, setConfig] = useState(() => defaultConfiguration(stage, context, links))
  const [confirmed, setConfirmed] = useState(false)
  const [notice, setNotice] = useState('')
  const [checks, setChecks] = useState(null)
  const report = current?.stage === stage ? current : history.find(item => item.stage === stage)
  function change(patch, replace = false) {
    setConfig(previous => replace ? patch : { ...previous, ...patch })
    setConfirmed(false)
    setChecks(null)
    setNotice('')
  }
  function restore(value) {
    const restored = { ...value, anchor: context.anchor }
    if (stage === 'evaluation') {
      restored.metrics = value.metrics.filter(key => EVALUATION_METRICS.includes(key))
    }
    change(restored, true)
  }
  async function action(type) {
    const result = await request(client => {
      if (type === 'run') return client.run(stage, config)
      if (type === 'save') return client.saveConfig(stage, config)
      return client.validate(stage, config)
    }, type === 'run')
    if (result && type === 'run') setConfirmed(false)
    if (result && type === 'save') setNotice('Đã lưu cấu hình.')
    if (result && type === 'validate') { setNotice('Cấu hình hợp lệ.'); setChecks(result) }
  }
  return <>
    <section className="mayfly-assessment__card">
      <h2>Đầu vào</h2>
      <p>{stageNotes[stage]}</p>
      <p>Detector <strong>{context.detector}</strong> · Volume · {context.horizon} phút · {context.target}</p>
      <p>Train: {context.split.train.start} → {context.split.train.end_exclusive} · Test: {context.split.test.start} → {context.split.test.end_exclusive} (giờ địa phương, không gồm mốc cuối).</p>
    </section>
    <section className="mayfly-assessment__card">
      <h2>Cấu hình</h2>
      <fieldset disabled={busy}>
        {stage === 'ha' && <HistoricalFields config={config} change={change} />}
        {stage === 'arima' && <ArimaFields config={config} change={change} />}
        {stage === 'forecast' && <ForecastFields config={config} change={change} history={history} forests={forests} />}
        {stage === 'evaluation' && <EvaluationFields config={config} change={change} history={history} />}
        <div className="mayfly-temporal__pagination">
          <button className="sci-action-chip" onClick={() => change(defaultConfiguration(stage, context, links), true)}>Khôi phục mặc định</button>
          <button className="sci-action-chip" onClick={async () => {
            const saved = await request(client => client.loadConfig(stage, context.anchor))
            if (saved) restore(saved)
            else if (saved === null) setNotice('Chưa có cấu hình đã lưu.')
          }}>Nạp cấu hình đã lưu</button>
          <button className="sci-action-chip" onClick={() => action('validate')}>Kiểm tra cấu hình</button>
          <button className="sci-action-chip" onClick={() => action('save')}>Lưu cấu hình</button>
        </div>
        <div className="mayfly-temporal__pagination">
          <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> Xác nhận cấu hình</label>
          <button className="sci-training-button" disabled={!confirmed || Boolean(active)} onClick={() => action('run')}>
            {report && !activeRun(report) ? 'Chạy lại' : { ha: 'Xây dựng Historical Average', arima: 'Huấn luyện ARIMA', forecast: 'Thực hiện dự báo', evaluation: 'Tính chỉ số' }[stage]}
          </button>
        </div>
      </fieldset>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {active && active !== report?.id && <p role="status">Đang có một lượt chạy Mayfly. Chọn lượt đang chạy trong lịch sử của bước tương ứng để theo dõi hoặc dừng.</p>}
      {checks?.counts && <PredictionCounts output={checks} />}
    </section>
    <section className="mayfly-assessment__card">
      <h2>Lịch sử</h2>
      <div className="mayfly-temporal__filters">
        <Select label="Lượt thực nghiệm" value={report?.id || ''} onChange={id => {
          const selected = history.find(item => item.id === id)
          setCurrent(selected || null)
          if (selected) chooseLinks(selected)
        }} options={[
          ['', 'Chọn lượt thực nghiệm'], ...history.filter(item => item.stage === stage)
            .map(item => [item.id, item.created_at.replace('T', ' ').slice(0, 19) + ' · ' + labels[item.status] + ' · ' + item.id.slice(0, 8)]),
        ]} />
      </div>
    </section>
    {report && <RunOutput report={report} history={history} api={api} request={request} busy={busy} go={go} restore={restore} />}
  </>
}

function ExperimentWorkspace({ groupId, anchor, requestedStage, evaluationId }) {
  const backend = useMayflyExperiment(groupId, anchor, evaluationId)
  const [stage, setStage] = useState(requestedStage || 'ha')
  const [links, setLinks] = useState({})
  const [visited, setVisited] = useState([])
  const { inputs, current, setCurrent, error } = backend
  if (!inputs) return <p role={error ? 'alert' : 'status'}>{error || 'Đang kiểm tra mô hình đã lưu…'}</p>
  const actualLinks = Object.fromEntries(STAGES.map(([key]) => [key, links[key] ||
    inputs.history.find(item => item.stage === key && item.confirmed)?.id]))
  const requestedIndex = STAGES.findIndex(([key]) => key === stage)
  const blockedIndex = STAGES.findIndex(([key], index) => index < requestedIndex && !actualLinks[key])
  const visibleStage = current?.stage || (blockedIndex >= 0 ? STAGES[blockedIndex][0] : STAGES[requestedIndex]?.[0] || 'ha')
  function go(next, id) {
    if (id) setLinks(previous => ({ ...previous, [visibleStage]: id }))
    setVisited(previous => previous.includes(visibleStage) ? previous : [...previous, visibleStage])
    setCurrent(null)
    setStage(next)
  }
  function chooseLinks(record) {
    setLinks(previous => ({ ...previous, ...(record.confirmed ? { [record.stage]: record.id } : {}) }))
  }
  return <>
    <MayflyWorkflowNav>
      {STAGES.map(([key, title], index) => <button key={key}
        className={key === visibleStage ? 'sci-training-button' : 'sci-action-chip'}
        aria-current={key === visibleStage ? 'step' : undefined}
        disabled={Boolean(index && !actualLinks[STAGES[index - 1][0]]) || activeRun(current) && key !== visibleStage}
        onClick={() => go(key)}>{title}</button>)}
    </MayflyWorkflowNav>
    {STAGES.filter(([key]) => key === visibleStage || visited.includes(key)).map(([key]) =>
      <div key={key} hidden={key !== visibleStage}>
        <StageForm stage={key} inputs={inputs} backend={backend} links={actualLinks} go={go} chooseLinks={chooseLinks} />
      </div>)}
  </>
}

export default function MayflyExperimentPage() {
  const { groupId } = useParams()
  const [params] = useSearchParams()
  const anchor = params.get('experiment')
  const { groups, isLoading, error } = useApprovedGroups()
  const allowed = groups.some(group => group.group_id === groupId && isMayflyAssessmentGroup(group))
  return <div className="sci-page sci-training-page mayfly-assessment mayfly-temporal mayfly-normalization mayfly-experiment">
    <ScientistBackLink to={'/scientist/datasets/groups/' + groupId + '/mayfly-forest?experiment=' + encodeURIComponent(anchor || '')}>Huấn luyện Random Forest</ScientistBackLink>
    <header className="sci-training-hero"><div className="sci-training-hero__icon"><ChartNoAxesCombined size={26} /></div>
      <div className="sci-training-hero__text"><h1>Baseline, dự báo và đánh giá</h1><p>MnDOT Mayfly</p></div>
    </header>
    {isLoading ? <p role="status">Đang kiểm tra quyền…</p>
      : error || !allowed ? <p role="alert">{error || 'Không có quyền truy cập Mayfly.'}</p>
        : !anchor ? <p role="alert">Chọn một thí nghiệm Random Forest đã xác nhận.</p>
          : <ExperimentWorkspace key={groupId + anchor + params.get('stage') + params.get('evaluation')}
            groupId={groupId} anchor={anchor} requestedStage={params.get('stage')} evaluationId={params.get('evaluation')} />}
  </div>
}
