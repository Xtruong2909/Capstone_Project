import { useRef, useState } from 'react'
import { CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts'
import { useRelationshipJob, useRelationshipProfile } from '../../../hooks/useRelationshipEda'

const strength = [
  ['Very weak', 'Rất yếu'], ['Weak', 'Yếu'], ['Moderate', 'Trung bình'],
  ['Strong', 'Mạnh'], ['Very strong', 'Rất mạnh'],
]
const methods = ['pearson', 'spearman']
const label = (column) => column.unit ? `${column.name} (${column.unit})` : column.name
const cellKey = (x, y) => JSON.stringify([x, y])

function JobNotice({ state, text }) {
  if (state.error) return <p role="alert">{text('Analysis failed. Please try again.', 'Phân tích thất bại. Vui lòng thử lại.')}</p>
  if (!state.loading) return null
  const job = state.job
  if (!job || job.status === 'QUEUED') {
    return <p role="status">{text('Preparing or waiting in queue…', 'Đang chuẩn bị hoặc chờ đến lượt…')}</p>
  }
  return <p role="status">{job && job.completed_sessions < job.total_sessions
    ? `${text('Reading recordings', 'Đang đọc phiên ghi')}: ${job.completed_sessions}/${job.total_sessions} · ${job.processed_rows.toLocaleString()} ${text('rows read', 'dòng đã đọc')}`
    : text('Calculating correlations…', 'Đang tính tương quan…')}</p>
}

function PairResults({ result, text, number, format }) {
  const [trend, setTrend] = useState(false)
  const [zoom, setZoom] = useState(1)
  const pair = result.pairs[0]
  const [x, y] = result.columns.map(label)
  const zoomDomain = ([min, max]) => {
    if (min === max) return ['auto', 'auto']
    const midpoint = min / 2 + max / 2
    const radius = (max / 2 - min / 2) / zoom
    return zoom === 1 ? [min, max] : [midpoint - radius, midpoint + radius]
  }
  const annotations = pair.reason === 'constant'
    ? text('At least one variable is constant among the valid pairs.', 'Ít nhất một biến không đổi trong các cặp hợp lệ.')
    : text('At least two valid pairs are required.', 'Cần ít nhất hai cặp quan sát hợp lệ.')
  return <>
    <section className="sci-eda__section">
      <h3>{pair.x} × {pair.y}</h3>
      <dl className="sci-eda__overview">
        {[['Pearson', format(pair.pearson)], ['Spearman', format(pair.spearman)],
          [text('Valid pairs', 'Cặp hợp lệ'), number(pair.valid)],
          [text('Excluded observations', 'Quan sát bị loại'), number(pair.excluded)]].map(([name, value]) =>
          <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
    </section>
    <section className="sci-eda__section">
      <h3>{text('Scatter plot', 'Biểu đồ phân tán')}</h3>
      {!pair.points.length ? <p>{text('No valid pairs.', 'Không có cặp quan sát hợp lệ.')}</p> : <>
        <p>{number(pair.points.length)} / {number(pair.valid)} {text('valid pairs shown', 'cặp hợp lệ được hiển thị')}.
          {pair.points.length < pair.valid && ` ${text('Deterministic systematic sample; correlations use all valid pairs.',
            'Lấy mẫu hệ thống theo thứ tự tệp và dòng; hệ số dùng toàn bộ cặp hợp lệ.')}`}</p>
        {pair.trend.length > 0 && <label><input type="checkbox" checked={trend}
          onChange={(event) => setTrend(event.target.checked)} /> {text('Linear trend line', 'Đường xu hướng tuyến tính')}</label>}
        <div className="sci-uv__actions">
          <button type="button" className="btn-secondary" disabled={zoom === 8}
            onClick={() => setZoom(zoom * 2)}>{text('Zoom in', 'Phóng to')}</button>
          <button type="button" className="btn-secondary" disabled={zoom === 1}
            onClick={() => setZoom(zoom / 2)}>{text('Zoom out', 'Thu nhỏ')}</button>
        </div>
        <div className="sci-uv__chart"><ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ left: 32, bottom: 28, right: 24, top: 15 }}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis type="number" dataKey="x" name={x} domain={zoomDomain(pair.x_domain)} allowDataOverflow
              label={{ value: x, position: 'insideBottom', offset: -16 }} />
            <YAxis type="number" dataKey="y" name={y} domain={zoomDomain(pair.y_domain)} allowDataOverflow
              label={{ value: y, angle: -90, position: 'insideLeft' }} />
            <Tooltip formatter={number} />
            <Scatter data={pair.points} fill="#2563eb" fillOpacity={0.55} isAnimationActive={false} />
            {trend && <Scatter data={pair.trend} line={{ stroke: '#b45309', strokeWidth: 2 }}
              shape={() => null} isAnimationActive={false} />}
          </ScatterChart>
        </ResponsiveContainer></div>
      </>}
    </section>
    <section className="sci-eda__section">
      <h3>{text('Interpretation', 'Nhận xét kết quả')}</h3>
      {pair.reason && <p>{annotations}</p>}
      {methods.map((method) => {
        const value = pair[method]
        if (value == null) return null
        const level = strength[Math.min(4, Math.floor(Math.abs(value) * 5))]
        const sign = value > 0 ? text('positive', 'thuận') : value < 0 ? text('negative', 'nghịch')
          : text('no clear direction', 'không có chiều rõ ràng')
        return <p key={method}><strong>{method === 'pearson' ? 'Pearson' : 'Spearman'}:</strong> {format(value)} · {sign} · {text(...level)}.
          {Math.abs(value) < 0.2 && ` ${text('No clear relationship by this measure.', 'Không có tương quan rõ ràng theo hệ số này.')}`}</p>
      })}
      <p>{text('Strength bands are descriptive only. Correlation does not imply causation or justify feature selection.',
        'Mức độ chỉ để tham khảo. Tương quan không chứng minh quan hệ nhân quả và không phải tiêu chí bắt buộc để chọn đặc trưng hoặc mô hình.')}</p>
    </section>
  </>
}

export function MatrixResults({ result, onPair, text, number, format, pairLoading = false }) {
  const [method, setMethod] = useState('pearson')
  const [page, setPage] = useState(0)
  const indexed = new Map(result.pairs.flatMap((pair) =>
    [[cellKey(pair.x, pair.y), pair], [cellKey(pair.y, pair.x), pair]]))
  const pairs = result.pairs.filter((pair) => pair.x !== pair.y)
  const pageSize = 20
  return <section className="sci-eda__section">
    <h3>{text('Correlation heatmap', 'Ma trận tương quan')}</h3>
    <label>{text('Coefficient', 'Hệ số')} <select value={method} onChange={(event) => setMethod(event.target.value)}>
      <option value="pearson">Pearson</option><option value="spearman">Spearman</option>
    </select></label>
    <p>{text('Blue −1 · neutral 0 · red +1 · — undefined', 'Xanh −1 · trung tính 0 · đỏ +1 · — không xác định')}</p>
    <p>{text('Select a cell to set X and Y, then click Analyze relationship to see the scatter plot.',
      'Chọn một ô để đặt X và Y, rồi bấm Phân tích mối quan hệ để xem biểu đồ phân tán.')}</p>
    <div className="sci-table-wrap"><table className="sci-table">
      <thead><tr><th scope="col">{text('Variable', 'Biến')}</th>{result.columns.map((column) =>
        <th scope="col" key={column.name}>{column.name}</th>)}</tr></thead>
      <tbody>{result.columns.map(({ name: y }) => <tr key={y}><th scope="row">{y}</th>
        {result.columns.map(({ name: x }) => {
          const pair = indexed.get(cellKey(x, y))
          const value = pair[method]
          const color = value == null ? '#e5e7eb' : value < 0
            ? `rgba(37, 99, 235, ${Math.abs(value) * 0.55})` : `rgba(220, 38, 38, ${value * 0.55})`
          return <td key={x}><button type="button" className="btn-secondary" style={{ background: color, color: '#0f172a' }}
            disabled={pairLoading} aria-label={`${x} × ${y}: ${format(value)}`}
            onClick={() => onPair(x, y)}>{format(value)}</button></td>
        })}</tr>)}</tbody>
    </table></div>
    <h3>{text('Pair summary', 'Bảng tổng hợp cặp biến')}</h3>
    <div className="sci-table-wrap"><table className="sci-table">
      <thead><tr>{['X', 'Y', 'Pearson', 'Spearman', text('Valid', 'Hợp lệ'), text('Excluded', 'Bị loại')]
        .map((header) => <th scope="col" key={header}>{header}</th>)}</tr></thead>
      <tbody>{pairs.slice(page * pageSize, (page + 1) * pageSize).map((pair) => <tr key={cellKey(pair.x, pair.y)}>
        <td>{pair.x}</td><td>{pair.y}</td><td>{format(pair.pearson)}</td><td>{format(pair.spearman)}</td>
        <td>{number(pair.valid)}</td><td>{number(pair.excluded)}</td>
      </tr>)}</tbody>
    </table></div>
    {pairs.length > pageSize && <div className="sci-uv__actions">
      <button type="button" className="btn-secondary" disabled={!page}
        onClick={() => setPage(page - 1)}>{text('Previous', 'Trang trước')}</button>
      <span>{page + 1} / {Math.ceil(pairs.length / pageSize)}</span>
      <button type="button" className="btn-secondary" disabled={(page + 1) * pageSize >= pairs.length}
        onClick={() => setPage(page + 1)}>{text('Next', 'Trang sau')}</button>
    </div>}
  </section>
}

function ScopeAnalysis({ datasetId, fileId, session, text, number }) {
  const [retry, setRetry] = useState(0)
  const profile = useRelationshipProfile(datasetId, fileId, session, retry)
  const [x, setX] = useState('')
  const [y, setY] = useState('')
  const [selection, setSelection] = useState([])
  const [pairConfig, setPairConfig] = useState(null)
  const [matrixConfig, setMatrixConfig] = useState(null)
  const pairAnchor = useRef(null)
  const pair = useRelationshipJob(datasetId, fileId, pairConfig)
  const matrix = useRelationshipJob(datasetId, fileId, matrixConfig)
  if (profile.loading) return <p role="status">{text('Loading quantitative variables…', 'Đang tải biến định lượng…')}</p>
  if (profile.error) return <p role="alert">{text('Could not load variables.', 'Không tải được danh sách biến.')}
    {' '}<button type="button" className="btn-secondary" onClick={() => setRetry(retry + 1)}>{text('Retry', 'Thử lại')}</button></p>
  const variables = profile.data
  if (variables.length < 2) return <p>{text('At least two quantitative variables are required.', 'Cần ít nhất hai biến định lượng.')}</p>
  const names = variables.map((column) => column.name)
  const selected = selection
  const config = { session_ids: session ? [session] : null }
  const selectPair = (a, b) => {
    setX(a)
    setY(b)
    setPairConfig({ ...config, mode: 'pair', columns: [a, b] })
  }
  const format = (value) => value == null ? '—' : number(Number(value.toFixed(3)))
  return <>
    <div className="sci-uv__actions">
      {[['X', x || names[0], setX], ['Y', y || names[1], setY]].map(([axis, value, update]) => <label key={axis}>
        {axis} <select value={value} onChange={(event) => update(event.target.value)}>
          {variables.map((column) => <option key={column.name} value={column.name}>{label(column)}</option>)}
        </select>
      </label>)}
      <button type="button" className="btn-primary" disabled={pair.loading}
        onClick={() => selectPair(x || names[0], y || names[1])}>
        {text('Analyze relationship', 'Phân tích mối quan hệ')}</button>
    </div>
    <div ref={pairAnchor}><JobNotice state={pair} text={text} /></div>
    {pair.job?.result && <PairResults key={pair.job.id} result={pair.job.result} text={text} number={number} format={format} />}
    <section className="sci-eda__section">
      <h3>{text('Matrix variables', 'Các biến đưa vào ma trận')}</h3>
      <details><summary>{text('Choose variables', 'Chọn biến')} ({selected.length}/{names.length})</summary>
        <div className="sci-uv__actions">{variables.map((column) => <label key={column.name}>
          <input type="checkbox" checked={selected.includes(column.name)}
            onChange={() => setSelection(names.filter((name) =>
              name === column.name ? !selected.includes(name) : selected.includes(name)))} /> {label(column)}
        </label>)}</div>
      </details>
      <button type="button" className="btn-secondary" disabled={selected.length < 2 || matrix.loading}
        onClick={() => setMatrixConfig({ ...config, mode: 'matrix', columns: selected })}>
        {text('Calculate heatmap', 'Tính ma trận tương quan')}</button>
      <JobNotice state={matrix} text={text} />
    </section>
    {matrix.job?.result && <MatrixResults key={matrix.job.id} result={matrix.job.result}
      onPair={(a, b) => {
        setX(a)
        setY(b)
        setPairConfig(null)
        pairAnchor.current?.scrollIntoView({ block: 'center' })
      }}
      pairLoading={pair.loading} text={text} number={number} format={format} />}
  </>
}

export default function ScientistRelationshipPanel({ datasetId, fileId, source, text, number, visible }) {
  const [session, setSession] = useState('')
  return <section className="sci-eda__understanding sci-uv" hidden={!visible}>
    <h2>{text('Bivariate & multivariate analysis', 'Phân tích mối quan hệ giữa các biến')}</h2>
    <label className="sci-eda__field">{text('Recording scope', 'Phạm vi phiên ghi')}
      <select value={session} onChange={(event) => setSession(event.target.value)}>
        <option value="">{text('Entire dataset', 'Toàn bộ dataset')}</option>
        {source.sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.filename}</option>)}
      </select>
    </label>
    {source.sessions.length ? <ScopeAnalysis key={`${datasetId}/${fileId}/${session}`} datasetId={datasetId}
      fileId={fileId} session={session} text={text} number={number} />
      : <p>{text('No approved source files.', 'Không có tệp nguồn đã duyệt.')}</p>}
  </section>
}
