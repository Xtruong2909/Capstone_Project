import { useState } from 'react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts'
import { useRelationshipJob, useRelationshipProfile } from '../../../hooks/useRelationshipEda'
import EdaMethods from '../components/EdaMethods'
import { correlationColor } from '../utils/correlationColor'
import './ScientistRelationshipResults.css'

const strength = [
  ['Very weak', 'Rất yếu'], ['Weak', 'Yếu'], ['Moderate', 'Trung bình'],
  ['Strong', 'Mạnh'], ['Very strong', 'Rất mạnh'],
]
const methods = ['pearson', 'spearman']
const label = (column) => column.unit ? `${column.name} (${column.unit})` : column.name
const cellKey = (x, y) => JSON.stringify([x, y])
const levels = [
  ['vehicle', 'Per vehicle', 'Theo phương tiện'],
  ['observation', 'Per observation', 'Theo bản ghi quan sát'],
]
const pneumaLevels = new Map([
  ['traveled_d', 'vehicle'], ['avg_speed', 'vehicle'],
  ['speed', 'observation'], ['lon_acc', 'observation'], ['lat_acc', 'observation'],
])

export function relationshipVariables(columns, level) {
  return [...pneumaLevels].filter(([, unit]) => unit === level).flatMap(([name, unit]) => {
    const column = columns.find((item) => item.name.trim().toLowerCase() === name)
    return column ? [{ ...column, name, observation_unit: unit }] : []
  })
}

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
  const coefficientExample = (method, symbol) => {
    if (pair[method] == null) return null
    const terms = pair.terms?.[method]
    const formatTerm = (value) => value.toLocaleString(text('en-US', 'vi-VN'), { maximumSignificantDigits: 8 })
    const prefix = terms ? `${symbol} = ${formatTerm(terms[0])} / ${formatTerm(terms[1])} ≈ ${format(pair[method])}`
      : `${symbol} ≈ ${format(pair[method])}`
    return `${prefix} · n = ${number(pair.valid)}`
  }
  const observationUnit = result.columns[0].observation_unit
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
      <EdaMethods step={3} text={text} items={[
        ['Pearson', 'r = Σ (xᵢ − x̄)(yᵢ − ȳ) / √[Σ (xᵢ − x̄)² · Σ (yᵢ − ȳ)²]',
          text('xᵢ and yᵢ form a valid pair; x̄ and ȳ are their means. The numeric example uses rescaled values to keep the calculation stable; r is unchanged.',
            'xᵢ và yᵢ là hai giá trị trong cùng cặp hợp lệ; x̄ và ȳ là trung bình tương ứng. Ví dụ dùng các giá trị đã đổi thang để tính ổn định; hệ số r không đổi.'),
          coefficientExample('pearson', 'r')],
        ['Spearman', 'ρ = Pearson(rank(X), rank(Y))',
          text('rank(X) and rank(Y) are the ranks among the valid pairs. Equal values get the average of their tied ranks.',
            'rank(X), rank(Y) là thứ hạng trên các cặp hợp lệ. Giá trị bằng nhau nhận trung bình các hạng bị trùng.'),
          coefficientExample('spearman', 'ρ')],
        [text('Valid pairs', 'Số cặp hợp lệ'), 'n = N − m',
          text('N is the number of checked pairs; m counts pairs excluded by missing or invalid values.',
            'N là số cặp được kiểm tra; m là số cặp bị loại vì thiếu hoặc không hợp lệ.'),
          `n = ${number(pair.valid + pair.excluded)} − ${number(pair.excluded)} = ${number(pair.valid)}`],
      ]} />
    </section>
    <section className="sci-eda__section">
      <h3>{text('Scatter plot', 'Biểu đồ phân tán')}</h3>
      {!pair.points.length ? <p>{text('No valid pairs.', 'Không có cặp quan sát hợp lệ.')}</p> : <>
        <p>{number(pair.points.length)} / {number(pair.valid)} {text('valid pairs shown', 'cặp hợp lệ được hiển thị')}.
          {observationUnit === 'vehicle' && ` ${text('Each point is one vehicle in one recording.', 'Mỗi điểm là một xe trong một phiên ghi.')}`}
          {observationUnit === 'observation' && ` ${text('Each point comes from one observation.', 'Mỗi điểm lấy từ một bản ghi quan sát.')}`}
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
        <p className="sci-relationship-axes"><span><strong>X:</strong> {x}</span><span><strong>Y:</strong> {y}</span></p>
        <div className="sci-uv__chart"><ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ left: 32, bottom: 28, right: 24, top: 15 }}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis type="number" dataKey="x" name={x} domain={zoomDomain(pair.x_domain)} allowDataOverflow />
            <YAxis type="number" dataKey="y" name={y} domain={zoomDomain(pair.y_domain)} width={72} allowDataOverflow />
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
        const sign = observationUnit && Math.abs(value) < 0.05 ? text('near zero', 'gần bằng 0')
          : value > 0 ? text('positive', 'thuận') : value < 0 ? text('negative', 'nghịch')
          : text('no clear direction', 'không có chiều rõ ràng')
        return <p key={method}><strong>{method === 'pearson' ? 'Pearson' : 'Spearman'}:</strong> {format(value)} · {sign} · {text(...level)}.
          {Math.abs(value) < 0.2 && ` ${text('No clear relationship by this measure.', 'Không có tương quan rõ ràng theo hệ số này.')}`}</p>
      })}
      {observationUnit && <p>{text('Pearson measures linear association. Spearman compares ranks to measure whether two variables generally rise or fall together.',
        'Pearson đo mức độ liên hệ theo đường thẳng. Spearman so sánh thứ hạng để xem hai biến có xu hướng cùng tăng hoặc biến đổi ngược chiều hay không.')}</p>}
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
  const level = levels.find(([key]) => key === result.columns[0]?.observation_unit)
  return <section className="sci-eda__section">
    <h3>{text('Correlation heatmap', 'Ma trận tương quan')}{level && ` · ${text(level[1], level[2])}`}</h3>
    <label>{text('Coefficient', 'Hệ số')} <select value={method} onChange={(event) => setMethod(event.target.value)}>
      <option value="pearson">Pearson</option><option value="spearman">Spearman</option>
    </select></label>
    <p>{text('Blue −1 · neutral 0 · red +1 · — undefined', 'Xanh −1 · trung tính 0 · đỏ +1 · — không xác định')}</p>
    {onPair && <p>{text('Select a cell to set X and Y, then click Analyze relationship to see the scatter plot.',
      'Chọn một ô để đặt X và Y, rồi bấm Phân tích mối quan hệ để xem biểu đồ phân tán.')}</p>}
    <div className="sci-table-wrap"><table className="sci-table">
      <thead><tr><th scope="col">{text('Variable', 'Biến')}</th>{result.columns.map((column) =>
        <th scope="col" key={column.name}>{column.name}</th>)}</tr></thead>
      <tbody>{result.columns.map(({ name: y }) => <tr key={y}><th scope="row">{y}</th>
        {result.columns.map(({ name: x }) => {
          const pair = indexed.get(cellKey(x, y))
          const value = pair[method]
          const color = correlationColor(value)
          const content = <>{format(value)}{level && <><br /><small>n = {number(pair.valid)}</small></>}</>
          return <td key={x} style={onPair ? undefined : { background: color }}>{onPair
            ? <button type="button" className="btn-secondary" style={{ background: color, color: '#0f172a' }}
            disabled={pairLoading || Boolean(level && x === y)}
            aria-label={`${x} × ${y}: ${format(value)}${level ? ` · ${number(pair.valid)} ${text('valid pairs', 'cặp hợp lệ')}` : ''}`}
            onClick={() => onPair(x, y)}>{content}</button> : content}</td>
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

function ScopeAnalysis({ datasetId, fileId, session, text, number, pneuma }) {
  const [retry, setRetry] = useState(0)
  const [level, setLevel] = useState('vehicle')
  const profile = useRelationshipProfile(datasetId, fileId, session, retry)
  if (profile.loading) return <p role="status">{text('Loading quantitative variables…', 'Đang tải biến định lượng…')}</p>
  if (profile.error) return <p role="alert">{text('Could not load variables.', 'Không tải được danh sách biến.')}
    {' '}<button type="button" className="btn-secondary" onClick={() => setRetry(retry + 1)}>{text('Retry', 'Thử lại')}</button></p>
  if (!Array.isArray(profile.data) || profile.data.some((column) => typeof column?.name !== 'string')) {
    return <p role="alert">{text('The server returned invalid variable metadata.', 'Máy chủ trả về thông tin biến không hợp lệ.')}</p>
  }
  const variables = pneuma ? relationshipVariables(profile.data, level) : profile.data
  return <>
    {pneuma && <label className="sci-eda__field">{text('Analysis level', 'Cấp độ phân tích')}
      <select value={level} onChange={(event) => setLevel(event.target.value)}>
        {levels.map(([key, en, vi]) => <option value={key} key={key}>{text(en, vi)}</option>)}
      </select>
    </label>}
    {pneuma && level === 'vehicle' && <p>{text('Within each recording, repeated vehicle values are counted once. Conflicting or missing values are not used in the affected pairs.',
      'Mỗi xe chỉ được tính một lần trong từng phiên. Nếu giá trị bị thiếu hoặc các bản ghi của xe không nhất quán, cặp dùng biến đó sẽ không được tính.')}</p>}
    <RelationshipControls key={level} {...{ datasetId, fileId, session, text, number, variables, pneuma }} />
  </>
}

export function RelationshipControls({ datasetId, fileId, session, text, number, variables, pneuma }) {
  const [x, setX] = useState('')
  const [y, setY] = useState('')
  const [pairConfig, setPairConfig] = useState(null)
  const pair = useRelationshipJob(datasetId, fileId, pairConfig)
  if (variables.length < 2) return <p>{text('At least two quantitative variables are required.', 'Cần ít nhất hai biến định lượng.')}</p>
  const names = variables.map((column) => column.name)
  const xName = x || names[0]
  const yName = y || names[1]
  const config = { session_ids: session ? [session] : null }
  const selectPair = (a, b) => {
    setX(a)
    setY(b)
    setPairConfig({ ...config, mode: 'pair', columns: [a, b] })
  }
  const format = (value) => value == null ? '—' : number(Number(value.toFixed(3)))
  const supportedResult = (result) => result && (!pneuma ||
    (result.columns?.length >= 2 && result.columns.every((column) => column.observation_unit === variables[0].observation_unit)))
  const pairResult = pair.job?.result
  const staleWarning = text('The server did not confirm the analysis level. Update the backend and run again.',
    'Máy chủ chưa xác nhận cấp độ phân tích. Hãy cập nhật backend rồi tính lại.')
  return <>
    <div className="sci-uv__actions">
      {[['X', xName, yName, setX], ['Y', yName, xName, setY]].map(([axis, value, other, update]) => <label key={axis}>
        {axis} <select value={value} onChange={(event) => {
          update(event.target.value)
          if (pneuma) setPairConfig(null)
        }}>
          {variables.map((column) => <option key={column.name} value={column.name} disabled={pneuma && column.name === other}>{label(column)}</option>)}
        </select>
      </label>)}
      {pneuma && <button type="button" className="btn-secondary" onClick={() => {
        setX(yName)
        setY(xName)
        setPairConfig(null)
      }}>{text('Swap X and Y', 'Đảo X và Y')}</button>}
      <button type="button" className="btn-primary" disabled={pair.loading}
        onClick={() => selectPair(xName, yName)}>
        {text('Analyze relationship', 'Phân tích mối quan hệ')}</button>
    </div>
    <JobNotice state={pair} text={text} />
    {supportedResult(pairResult) && <PairResults key={pair.job.id} result={pairResult} text={text} number={number} format={format} />}
    {pairResult && !supportedResult(pairResult) && <p role="alert">{staleWarning}</p>}
  </>
}

const autoGroups = [
  ['motion', 'Motion', 'Động học'], ['trajectory', 'Trajectory attributes', 'Đặc điểm quỹ đạo'],
  ['space', 'Spatial distribution', 'Phân bố không gian'],
  ['vehicle_type', 'Vehicle classes', 'Loại phương tiện'],
  ['time', 'Speed over time', 'Tốc độ theo thời gian'], ['matrix', 'Correlation matrices', 'Ma trận tương quan'],
]

function AutoBox({ analysis, text, number }) {
  const { groups, unit, observation_unit: level } = analysis
  const low = Math.min(...groups.map((group) => group.min))
  const high = Math.max(...groups.map((group) => group.max))
  const x = (value) => high === low ? 390 : 180 + 420 * (value - low) / (high - low)
  return <>
    <p>{level === 'vehicle' ? text('One trajectory per vehicle per recording.', 'Một quỹ đạo mỗi xe trong từng phiên.')
      : text('Each valid observation point counts once.', 'Mỗi điểm quan sát hợp lệ được tính một lần.')} · {unit}</p>
    <div className="sci-table-wrap"><svg width="640" height={groups.length * 34 + 25}
      role="img" aria-label={text('Boxplots by vehicle class', 'Biểu đồ hộp theo loại phương tiện')}>
      {groups.map((group, index) => {
        const y = 18 + index * 34
        return <g key={group.category}>
          <title>{group.category}: {number(group.q1)} / {number(group.median)} / {number(group.q3)} {unit}</title>
          <text x="8" y={y + 4} fontSize="13">{group.category.slice(0, 22)}</text>
          <line x1={x(group.whisker_low)} x2={x(group.whisker_high)} y1={y} y2={y} stroke="#2563eb" />
          <rect x={x(group.q1)} y={y - 8} width={Math.max(1, x(group.q3) - x(group.q1))} height="16" fill="#dbeafe" stroke="#2563eb" />
          <line x1={x(group.median)} x2={x(group.median)} y1={y - 8} y2={y + 8} stroke="#1e3a8a" />
        </g>
      })}
      <text x="180" y={groups.length * 34 + 12} fontSize="12">{number(low)} {unit}</text>
      <text x="600" y={groups.length * 34 + 12} textAnchor="end" fontSize="12">{number(high)} {unit}</text>
    </svg></div>
    <div className="sci-table-wrap"><table className="sci-table">
      <thead><tr>{[text('Type', 'Loại xe'), 'n', text('Mean', 'Trung bình'), text('Median', 'Trung vị'),
        text('Std', 'Độ lệch chuẩn'), 'Q1', 'Q3', 'IQR'].map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
      <tbody>{groups.map((group) => <tr key={group.category}><th scope="row">{group.category}</th>
        {['count', 'mean', 'median', 'std', 'q1', 'q3', 'iqr'].map((key) => <td key={key}>{number(group[key])}</td>)}
      </tr>)}</tbody>
    </table></div>
  </>
}

function AutoTime({ analysis, text, number }) {
  const [selected, setSelected] = useState(0)
  const { recordings, interval } = analysis
  const bins = recordings[selected].bins
  const low = bins.reduce((best, bin) => bin.mean < best.mean ? bin : best)
  const high = bins.reduce((best, bin) => bin.mean > best.mean ? bin : best)
  const data = bins.flatMap((bin, index, values) => {
    const prior = values[index - 1]
    return prior && bin.second - prior.second > interval ? [{ second: prior.second + interval, mean: null }, bin] : [bin]
  })
  return <>
    <label>{text('Recording', 'Phiên ghi')} <select value={selected} onChange={(event) => setSelected(Number(event.target.value))}>
      {recordings.map((recording, index) => <option key={recording.session_id} value={index}>{recording.filename}</option>)}
    </select></label>
    <p>{text('60-second bins. Missing intervals break the line; recordings are never joined.',
      'Mỗi khoảng dài 60 giây. Khoảng thiếu làm ngắt đường biểu đồ; không nối các phiên ghi.')}</p>
    <p>{text('Lowest / highest mean speed in this recording', 'Tốc độ trung bình thấp nhất / cao nhất trong phiên')}:
      {' '}{number(low.mean)} km/h ({number(low.second)} s) / {number(high.mean)} km/h ({number(high.second)} s).</p>
    <div className="sci-uv__chart"><ResponsiveContainer width="100%" height="100%">
      <LineChart data={data}><CartesianGrid strokeDasharray="3 3" />
        <XAxis type="number" dataKey="second" domain={['dataMin', 'dataMax']} unit=" s" />
        <YAxis unit=" km/h" /><Tooltip formatter={(value, name, item) => [number(value) + ' km/h',
          text('Mean speed', 'Tốc độ trung bình') + ' · n = ' + number(item.payload.count)]} />
        <Line dataKey="mean" stroke="#2563eb" connectNulls={false} dot={recordings[selected].bins.length < 2} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer></div>
  </>
}

function AutoRelation({ analysis, text, number, format }) {
  if (analysis.pair && (analysis.reason == null || analysis.reason === 'constant')) {
    return <PairResults result={{ columns: analysis.columns, pairs: [analysis.pair] }} {...{ text, number, format }} />
  }
  if (analysis.reason) return <p>{analysis.reason === 'missing_columns'
    ? text('Missing columns: ', 'Thiếu cột: ') + analysis.missing.join(', ')
    : analysis.reason === 'constant'
      ? text('At least one variable is constant.', 'Ít nhất một biến không đổi.')
      : text('Not enough valid observations.', 'Không đủ quan sát hợp lệ.')}
  {analysis.pair && ` · n = ${number(analysis.pair.valid)} · ${text('Excluded', 'Bị loại')}: ${number(analysis.pair.excluded)}`}</p>
  if (analysis.groups) return <AutoBox {...{ analysis, text, number }} />
  if (analysis.recordings) return <AutoTime {...{ analysis, text, number }} />
  return <>
    <p>{number(analysis.points.length)} / {number(analysis.valid)} {text('valid coordinate pairs displayed (systematic sample).',
      'cặp tọa độ hợp lệ được hiển thị (lấy mẫu hệ thống).')}
      {' '}{text('Point concentration is not traffic density.', 'Mật độ điểm quan sát không phải mật độ giao thông.')}</p>
    <div className="sci-uv__chart"><ResponsiveContainer width="100%" height="100%">
      <ScatterChart><CartesianGrid strokeDasharray="3 3" />
        <XAxis type="number" dataKey="x" name="lon" unit="°" domain={['dataMin', 'dataMax']} />
        <YAxis type="number" dataKey="y" name="lat" unit="°" domain={['dataMin', 'dataMax']} />
        <Tooltip /><Scatter data={analysis.points} fill="#2563eb" isAnimationActive={false} />
      </ScatterChart>
    </ResponsiveContainer></div>
  </>
}

function AutoResults({ result, text, number }) {
  const { analyses, matrices } = result
  const success = analyses.filter((item) => !item.reason)
  const firstResult = success[0] ?? analyses[0]
  const [active, setActive] = useState(firstResult?.group ?? 'summary')
  const [pairIndex, setPairIndex] = useState(null)
  const visible = analyses.filter((item) => item.group === active)
  const selected = visible[pairIndex] ?? visible.find((item) => !item.reason) ?? visible[0]
  const sections = [...autoGroups, ['summary', 'Summary and limitations', 'Nhận xét tổng hợp']]
  const [, titleEn, titleVi] = sections.find(([key]) => key === active)
  const pairs = success.filter((item) => item.pair).map((item) => item.pair)
  const ranked = [...pairs].sort((a, b) => Math.abs(b.pearson) - Math.abs(a.pearson))
  const redundant = ranked.filter((pair) => Math.max(Math.abs(pair.pearson), Math.abs(pair.spearman)) >= .8)
  const spatial = success.find((item) => item.group === 'space')
  const temporal = success.find((item) => item.group === 'time')
  const byClass = success.filter((item) => item.group === 'vehicle_type' && item.groups.length > 1)
  const format = (value) => value == null ? '—' : number(Number(value.toFixed(3)))
  return <div className="sci-eda__section sci-auto-results">
    <h3>{text('Results overview', 'Tổng quan kết quả')}</h3>
    <dl className="sci-auto-results__metrics">
      {[[text('Proposed', 'Đề xuất'), analyses.length], [text('Completed', 'Hoàn thành'), success.length],
        [text('Skipped', 'Bỏ qua'), analyses.length - success.length]].map(([label, count]) =>
        <div key={label}><dt>{label}</dt><dd>{number(count)}</dd></div>)}
    </dl>
    <p>{number(result.observations)} {text('observation points', 'điểm quan sát')} · {number(result.vehicles)} {text('trajectories by recording', 'quỹ đạo theo phiên')}</p>
    <div className="sci-auto-results__nav" role="group" aria-label={text('Result sections', 'Các mục kết quả')}>
      {sections.map(([key, en, vi]) => <button key={key} type="button" aria-pressed={active === key}
        onClick={() => { setActive(key); setPairIndex(null) }}>
        {text(en, vi)}
      </button>)}
    </div>
    <section className="sci-auto-results__panel" aria-label={text(titleEn, titleVi)}>
      <h3>{text(titleEn, titleVi)}</h3>
      {active === 'matrix' && (matrices.length > 0
        ? matrices.map((matrix) => <MatrixResults key={matrix.columns[0].observation_unit} result={matrix} {...{ text, number, format }} />)
        : <p>{text('No eligible variables.', 'Không có biến đủ điều kiện.')}</p>)}
      {visible.length > 1 && <label className="sci-auto-results__pair">{text('Variable pair', 'Cặp biến')}
        <select value={visible.indexOf(selected)} onChange={(event) => setPairIndex(Number(event.target.value))}>
          {visible.map((item, index) => <option key={item.x + '/' + item.y} value={index}>
            {item.x} × {item.y}{item.reason && ' · ' + text('Skipped', 'Bỏ qua')}
          </option>)}
        </select>
      </label>}
      {selected && <AutoRelation key={selected.x + '/' + selected.y} analysis={selected} {...{ text, number, format }} />}
      {active === 'summary' && <>
      {ranked.map((pair) => <p key={pair.x + '/' + pair.y}>{pair.x} × {pair.y}: Pearson {format(pair.pearson)} ·
        {' '}Spearman {format(pair.spearman)} · n = {number(pair.valid)}</p>)}
      <p>{text('Potential redundancy (|r| or |ρ| ≥ 0.8)', 'Cặp có thể dư thừa (|r| hoặc |ρ| ≥ 0,8)')}: {redundant.map((pair) => pair.x + ' × ' + pair.y).join(', ') || '—'}</p>
      {spatial && <p>{text('Observed area', 'Phạm vi quan sát')}: lon {spatial.bounds.slice(0, 2).map(format).join(' → ')}° · lat {spatial.bounds.slice(2).map(format).join(' → ')}°.
        {' '}{text('This describes observation coverage, not traffic density.', 'Đây là phạm vi điểm quan sát, không phải mật độ giao thông.')}</p>}
      {byClass.map((item) => {
        const ordered = [...item.groups].sort((a, b) => a.median - b.median)
        const low = ordered[0], high = ordered.at(-1)
        return <p key={item.y}>{item.y} · {text('Range of group medians', 'Khoảng trung vị giữa các nhóm')}: {
          format(low.median)} ({low.category}) → {format(high.median)} ({high.category}) {item.unit}.</p>
      })}
      {temporal && <p>{text('Speed over time', 'Tốc độ theo thời gian')}: {number(temporal.recordings.length)} {
        text('recordings with valid 60-second windows. Compare within each recording, not across gaps.',
          'phiên có khoảng 60 giây hợp lệ. Chỉ so sánh trong từng phiên, không nối qua khoảng gián đoạn.')}</p>}
      {result.unidentified_rows > 0 && <p>{number(result.unidentified_rows)} {text('source rows without a valid trajectory ID were not used at trajectory level.',
        'dòng nguồn không có mã quỹ đạo hợp lệ không được dùng ở cấp quỹ đạo.')}</p>}
      <p>{text('Compare vehicle groups and recordings separately before selecting features. Samples are used only to draw scatter plots. Correlation is not causation and cannot select a forecasting model.',
        'Đối chiếu theo loại xe và phiên ghi trước khi chọn đặc trưng. Mẫu chỉ dùng để vẽ biểu đồ phân tán. Tương quan không chứng minh nhân quả, không tự loại biến và không quyết định mô hình dự báo.')}</p>
      </>}
    </section>
  </div>
}

function AutomaticAnalysis({ datasetId, fileId, session, text, number }) {
  const [config, setConfig] = useState(null)
  const state = useRelationshipJob(datasetId, fileId, config)
  const result = state.job?.result
  return <>
    <div className="sci-uv__actions">
      <button type="button" className="btn-primary" disabled={state.loading} onClick={() =>
        setConfig({ mode: 'auto', session_ids: session ? [session] : null })}>
        {text('Start automatic analysis', 'Bắt đầu phân tích tự động')}</button>
      <button type="button" className="btn-secondary" disabled={state.loading} onClick={() =>
        setConfig({ mode: 'auto', cached_only: true, session_ids: session ? [session] : null })}>
        {text('View saved result', 'Xem kết quả đã lưu')}</button>
    </div>
    {config?.cached_only && state.statusCode === 404
      ? <p role="status">{text('No saved result for this scope.', 'Chưa có kết quả lưu cho phạm vi này.')}</p>
      : <JobNotice state={state} text={text} />}
    {state.loading && result?.stages && <ul>{autoGroups.map(([key, en, vi]) => <li key={key}>{text(en, vi)}: {
      result.stages[key] === 'complete' ? text('Done', 'Đã xử lý')
        : result.stages[key] === 'running' ? text('Running', 'Đang xử lý') : text('Waiting', 'Đang chờ')}</li>)}</ul>}
    {state.job?.status === 'COMPLETED' && result?.analyses && <AutoResults key={state.job.id} {...{ result, text, number }} />}
  </>
}

export default function ScientistRelationshipPanel({ datasetId, fileId, source, text, number, visible }) {
  const [session, setSession] = useState('')
  const [mode, setMode] = useState('auto')
  const pneuma = source.profile === 'pneuma'
  return <section className="sci-eda__understanding sci-uv" hidden={!visible}>
    <h2>{text('Bivariate analysis', 'Phân tích mối quan hệ giữa các biến')}</h2>
    <label className="sci-eda__field">{text('Recording scope', 'Phạm vi phiên ghi')}
      <select value={session} onChange={(event) => setSession(event.target.value)}>
        <option value="">{source.batch_scope ? text('Entire batch', 'Toàn bộ batch') : text('Entire dataset', 'Toàn bộ dataset')}</option>
        {source.sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.filename}</option>)}
      </select>
    </label>
    {pneuma && <label className="sci-eda__field">{text('Analysis mode', 'Chế độ phân tích')}
      <select value={mode} onChange={(event) => setMode(event.target.value)}>
        <option value="auto">{text('Automatic analysis', 'Phân tích tự động')}</option>
        <option value="manual">{text('Manual analysis', 'Phân tích thủ công')}</option>
      </select>
    </label>}
    {source.sessions.length ? (pneuma && mode === 'auto'
      ? <AutomaticAnalysis key={`${datasetId}/${fileId}/${session}`} {...{ datasetId, fileId, session, text, number }} />
      : <ScopeAnalysis key={`${datasetId}/${fileId}/${session}`} {...{ datasetId, fileId, session, text, number, pneuma }} />)
      : <p>{text('No approved source files.', 'Không có tệp nguồn đã duyệt.')}</p>}
  </section>
}
