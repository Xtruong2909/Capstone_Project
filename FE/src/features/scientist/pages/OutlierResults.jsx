import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useOutlierDetails } from '../../../hooks/useOutlierEda'
import EdaMethods from '../components/EdaMethods'

const countOutliers = ({ below, above }) => below + above
const rate = (item) => item.valid ? 100 * countOutliers(item) / item.valid : null
const markedColor = '#b45309'

function Table({ labels, rows }) {
  return <div className="sci-table-wrap"><table className="sci-table">
    <thead><tr>{labels.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
    <tbody>{rows.map(([key, ...values]) => <tr key={key}>
      {values.map((value, i) => <td key={i}>{value}</td>)}
    </tr>)}</tbody>
  </table></div>
}

function BoxPlot({ result, label, text, number }) {
  const { stats, lower, upper, points } = result
  const low = Math.min(stats.min, lower ?? stats.min)
  const high = Math.max(stats.max, upper ?? stats.max)
  const x = (value) => low === high ? 360 : 50 + 620 * (value - low) / (high - low)
  const ticks = low === high ? [low] : Array.from({ length: 5 }, (_, index) => low + index * (high - low) / 4)
  return <figure className="sci-uv__box">
    <figcaption>{text('Box plot', 'Biểu đồ hộp')} · {label}</figcaption>
    <svg width="100%" viewBox="0 0 720 130" role="img" aria-label={text('Box plot with IQR whiskers and detection thresholds', 'Biểu đồ hộp có râu IQR và ngưỡng phát hiện')}>
      <line x1="50" x2="670" y1="91" y2="91" stroke="#94a3b8" />
      {ticks.map((value) => <text key={value} x={x(value)} y="112" textAnchor="middle">{number(value)}</text>)}
      {lower != null && [lower, upper].map((value, i) =>
        <line key={i} x1={x(value)} x2={x(value)} y1="14" y2="91" stroke={markedColor} strokeDasharray="4 3">
          <title>{`${i ? text('Upper bound', 'Ngưỡng trên') : text('Lower bound', 'Ngưỡng dưới')}: ${number(value)}`}</title>
        </line>)}
      <g>
        <title>{`Q1 ${number(stats.q1)} · Median ${number(stats.median)} · Q3 ${number(stats.q3)} · ${text('Whiskers', 'Râu hộp')}: ${number(stats.whisker_low)} – ${number(stats.whisker_high)}`}</title>
        <line x1={x(stats.whisker_low)} x2={x(stats.whisker_high)} y1="48" y2="48" stroke="#2563eb" />
        {[stats.whisker_low, stats.whisker_high].map((value, i) =>
          <line key={i} x1={x(value)} x2={x(value)} y1="42" y2="54" stroke="#2563eb" />)}
        <rect x={x(stats.q1)} y="37" width={Math.max(1, x(stats.q3) - x(stats.q1))} height="22" fill="#dbeafe" stroke="#2563eb" />
        <line x1={x(stats.median)} x2={x(stats.median)} y1="37" y2="59" stroke="#1d4ed8" strokeWidth="2" />
      </g>
      {points.map((point, i) => <circle key={i} cx={x(point.value)} cy={69 + i % 3 * 5} r="2.5" fill={markedColor}>
        <title>{`${label}: ${number(point.value)}`}</title>
      </circle>)}
    </svg>
    <small>{text('Blue: IQR whiskers and box. Dashed: selected thresholds. Dots: greatest exceedances.',
      'Màu xanh: hộp và râu IQR. Nét đứt: ngưỡng đã chọn. Chấm: điểm vượt ngưỡng nhiều nhất.')}
      {' '}{number(points.length)}/{number(countOutliers(result))} {text('outlier observations shown', 'quan sát ngoại lệ hiển thị')}.</small>
  </figure>
}

function DetailTable({ datasetId, fileId, job, text, number }) {
  const result = job.result
  const [session, setSession] = useState('')
  const [side, setSide] = useState('')
  const [page, setPage] = useState(1)
  const state = useOutlierDetails(datasetId, fileId, job.id, session, side, page)
  const above = text('Above upper bound', 'Vượt ngưỡng trên')
  const below = text('Below lower bound', 'Dưới ngưỡng dưới')
  return <>
    <div className="sci-uv__actions">
      <label>{text('File', 'Tệp')} <select value={session} onChange={(event) => { setSession(event.target.value); setPage(1) }}>
        <option value="">{text('All analyzed files', 'Tất cả tệp đã phân tích')}</option>
        {result.files.map((file) => <option value={file.id} key={file.id}>{file.filename}</option>)}
      </select></label>
      <label>{text('Direction', 'Hướng ngoại lệ')} <select value={side} onChange={(event) => { setSide(event.target.value); setPage(1) }}>
        <option value="">{text('Both directions', 'Cả hai hướng')}</option>
        <option value="below">{below}</option><option value="above">{above}</option>
      </select></label>
    </div>
    {state.loading && <p role="status">{text('Loading details…', 'Đang tải chi tiết…')}</p>}
    {state.error && <p role="alert">{text('Could not load details.', 'Không thể tải chi tiết.')}</p>}
    {state.data?.items.length > 0 && <Table labels={[
      text('File', 'Tệp'), 'Track ID', text('Timestamp (s)', 'Timestamp (s)'), text('Variable', 'Biến'),
      text('Value', 'Giá trị'), text('Lower bound', 'Ngưỡng dưới'), text('Upper bound', 'Ngưỡng trên'),
      text('Reason', 'Lý do'), text('Exceedance', 'Mức vượt'),
    ]} rows={state.data.items.map((row, i) => [i, row.filename, row.track ?? number(null), number(row.timestamp),
      result.column.name, number(row.value), number(result.lower), number(result.upper),
      row.side === 'below' ? below : above, number(row.severity)])} />}
    {state.data && !state.data.items.length && <p>{text('No outliers matching the filter.', 'Không có ngoại lệ phù hợp bộ lọc.')}</p>}
    {state.data?.total > state.data?.limit && <nav className="sci-eda__pagination">
      <button className="btn-secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>{text('Previous', 'Trước')}</button>
      <span>{number(page)} / {number(Math.ceil(state.data.total / state.data.limit))}</span>
      <button className="btn-secondary" disabled={page * state.data.limit >= state.data.total} onClick={() => setPage(page + 1)}>{text('Next', 'Sau')}</button>
    </nav>}
    <small>{text('Sorted by exceedance. Timestamp is relative to the source where available.',
      'Sắp xếp theo độ vượt ngưỡng. Timestamp là thời gian tương đối theo nguồn nếu có.')}</small>
  </>
}

export default function OutlierResults({ datasetId, fileId, job, text, number }) {
  const result = job.result
  const [sort, setSort] = useState('rate')
  const { stats } = result
  const iqr = result.method === 'iqr'
  const unit = result.column.unit || text('unit unknown', 'chưa rõ đơn vị')
  const variable = `${result.column.name} (${unit})`
  const percent = (value) => value == null ? number(null) : `${number(value)}%`
  const ranked = [...result.files].filter((file) => file.valid).sort((a, b) => rate(b) - rate(a))
  const files = [...result.files].sort((a, b) => sort === 'rate' ? (rate(b) ?? -1) - (rate(a) ?? -1)
    : a.filename.localeCompare(b.filename, undefined, { numeric: true }))
  const metrics = [
    [text('Total observations', 'Tổng quan sát'), result.observations],
    [text('Valid analyzed', 'Hợp lệ đã phân tích'), result.valid],
    [text('Excluded: missing or invalid', 'Không tính: thiếu hoặc không hợp lệ'), result.observations - result.valid],
    [text('Missing observations', 'Quan sát thiếu'), result.missing],
    [text('Invalid numeric observations', 'Quan sát số không hợp lệ'), result.invalid],
    [text('Lower bound', 'Ngưỡng dưới'), result.lower], [text('Upper bound', 'Ngưỡng trên'), result.upper],
    [text('Below', 'Ngoại lệ dưới'), result.below], [text('Above', 'Ngoại lệ trên'), result.above],
    [text('Potential outliers', 'Tổng ngoại lệ tiềm năng'), countOutliers(result)],
    [text('Outlier rate', 'Tỷ lệ ngoại lệ'), percent(rate(result))],
    ...(iqr ? [['Q1', stats.q1], ['Q3', stats.q3], ['IQR', stats.iqr]]
      : [[text('Mean', 'Trung bình'), stats.mean], [text('Population std', 'Độ lệch chuẩn tổng thể'), stats.std]]),
  ]
  const histogram = result.histogram.map((bin) => ({ ...bin, center: (bin.from + bin.to) / 2 }))
  const chartLow = Math.min(stats.min, result.lower ?? stats.min)
  const chartHigh = Math.max(stats.max, result.upper ?? stats.max)
  return <>
    <section className="sci-eda__section">
      <h3>2. {text('Outlier statistics', 'Thống kê kết quả')}</h3>
      <p>{variable} · {job.scope === 'dataset' ? text('Common dataset thresholds', 'Ngưỡng chung toàn dataset')
        : text('Thresholds for the selected file', 'Ngưỡng riêng phần tệp đã chọn')} · {iqr ? 'IQR' : 'Z-score'} ({number(result.threshold)})</p>
      <dl className="sci-eda__overview">{metrics.map(([label, value]) => <div key={label}>
        <dt>{label}</dt><dd>{typeof value === 'string' ? value : number(value)}</dd>
      </div>)}</dl>
      {!result.valid && <p role="status">{text('No valid numeric observations.', 'Không có quan sát số hợp lệ.')}</p>}
      {iqr && stats.iqr === 0 && <p>{text('IQR = 0: the bounds coincide. Values differing from the quartiles can be flagged; this does not imply a data error.',
        'IQR = 0: hai ngưỡng trùng nhau. Giá trị khác tứ phân vị có thể bị đánh dấu, không đồng nghĩa dữ liệu sai.')}</p>}
      {!iqr && stats.std === 0 && <p>{text('Standard deviation = 0; Z-score is undefined and no values are flagged.',
        'Độ lệch chuẩn = 0; không tính Z-score và không đánh dấu giá trị.')}</p>}
      {!iqr && <p>{text('Z-score can be less suitable for strongly skewed distributions.', 'Z-score có thể kém phù hợp khi phân phối lệch mạnh.')}</p>}
      <small>{text('Rates divide by valid observations; quartiles are exact with linear interpolation.',
        'Mẫu số của tỷ lệ là số quan sát hợp lệ; phân vị tính chính xác bằng nội suy tuyến tính.')}
        {' '}{result.stats_from_step_two && text('Statistics reused from step 2.', 'Đã tái sử dụng thống kê từ bước 2.')}</small>
      <EdaMethods step={5} text={text} items={[
        [text('Detection bounds', 'Hai ngưỡng phát hiện'), iqr ? 'IQR = Q3 − Q1\nL = Q1 − k × IQR; U = Q3 + k × IQR'
          : 'z = (x − μ) / σ\nL = μ − k × σ; U = μ + k × σ',
          iqr ? text('Q1 and Q3 are the 25th and 75th percentiles; k adjusts the bounds L and U.',
            'Q1 và Q3 là phân vị 25% và 75%; k điều chỉnh ngưỡng dưới L và ngưỡng trên U.')
            : text('x is the observation; μ is the mean, σ is population standard deviation, and k is the cutoff for |z|.',
              'x là giá trị đang xét; μ là trung bình, σ là độ lệch chuẩn tổng thể, k là ngưỡng của |z|.'),
          result.lower == null ? null : iqr
            ? `L = ${number(stats.q1)} − ${number(result.threshold)} × ${number(stats.iqr)} ≈ ${number(result.lower)}\nU = ${number(stats.q3)} + ${number(result.threshold)} × ${number(stats.iqr)} ≈ ${number(result.upper)} ${unit}`
            : `L = ${number(stats.mean)} − ${number(result.threshold)} × ${number(stats.std)} ≈ ${number(result.lower)}\nU = ${number(stats.mean)} + ${number(result.threshold)} × ${number(stats.std)} ≈ ${number(result.upper)} ${unit}`],
        [text('Outlier rate', 'Tỷ lệ ngoại lệ'), 'p = [(nₗ + nᵤ) / n] × 100%',
          text('nₗ counts values below L; nᵤ counts values above U; n counts only valid values.',
            'nₗ là số điểm dưới L, nᵤ là số điểm trên U, n là số giá trị hợp lệ.'),
          result.valid ? `p = [(${number(result.below)} + ${number(result.above)}) / ${number(result.valid)}] × 100% ≈ ${percent(rate(result))}` : null],
      ]} />
    </section>
    {result.valid > 0 && <section className="sci-eda__section">
      <h3>3. {text('Outlier charts', 'Biểu đồ ngoại lệ')}</h3>
      <BoxPlot result={result} label={variable} text={text} number={number} />
      <h4>{text('Histogram with detection thresholds', 'Histogram theo ngưỡng phát hiện')}</h4>
      <div className="sci-uv__chart"><ResponsiveContainer width="100%" height="100%">
        <BarChart data={histogram} margin={{ left: 30, bottom: 30, right: 18 }}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="center" type="number" domain={chartLow === chartHigh ? ['auto', 'auto'] : [chartLow, chartHigh]}
            tickFormatter={number} label={{ value: variable, position: 'insideBottom', offset: -18 }} />
          <YAxis tickFormatter={number} label={{ value: text('Observations', 'Quan sát'), angle: -90, position: 'insideLeft' }} />
          <Tooltip formatter={number} labelFormatter={(_, items) => items?.[0] ? `${number(items[0].payload.from)} – ${number(items[0].payload.to)} ${unit}` : ''} />
          <Legend verticalAlign="top" />
          <Bar dataKey="inside" stackId="bins" fill="#2563eb" name={text('Within bounds', 'Trong ngưỡng')} isAnimationActive={false} />
          <Bar dataKey="below" stackId="bins" fill="#b45309" name={text('Below', 'Dưới ngưỡng')} isAnimationActive={false} />
          <Bar dataKey="above" stackId="bins" fill="#be185d" name={text('Above', 'Trên ngưỡng')} isAnimationActive={false} />
          {result.lower != null && [result.lower, result.upper].map((bound, index) =>
            <ReferenceLine x={bound} key={index} stroke="#111827" strokeDasharray="4 3" ifOverflow="extendDomain" />)}
        </BarChart>
      </ResponsiveContainer></div>
      <small>{text('Dashed lines mark the detection thresholds.', 'Nét đứt là ngưỡng phát hiện.')}</small>
      {result.files.length > 1 && <>
        <h4>{text('Outlier rate by file', 'Tỷ lệ ngoại lệ theo tệp')}</h4>
        <div className="sci-uv__chart"><ResponsiveContainer width="100%" height="100%">
          <BarChart data={files.map((file) => ({ ...file, rate: rate(file) }))} margin={{ left: 20, bottom: 25 }}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="filename" minTickGap={28} label={{ value: text('File', 'Tệp'), position: 'insideBottom', offset: -14 }} />
            <YAxis tickFormatter={percent} />
            <Tooltip formatter={percent} />
            <Bar dataKey="rate" name={text('Outlier rate', 'Tỷ lệ ngoại lệ')} fill="#2563eb" isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer></div>
      </>}
    </section>}
    <section className="sci-eda__section">
      <h3>4. {text('Details and findings', 'Chi tiết và nhận xét')}</h3>
      <label>{text('Sort file summary', 'Sắp xếp bảng tệp')} <select value={sort} onChange={(event) => setSort(event.target.value)}>
        <option value="rate">{text('Highest outlier rate', 'Tỷ lệ ngoại lệ cao nhất')}</option>
        <option value="name">{text('File name', 'Tên tệp')}</option>
      </select></label>
      <Table labels={[text('File', 'Tệp'), text('Valid', 'Hợp lệ'), text('Below', 'Dưới'), text('Above', 'Trên'),
        text('Total', 'Tổng'), text('Rate', 'Tỷ lệ')]} rows={files.map((file) =>
        [file.id, file.filename, number(file.valid), number(file.below), number(file.above), number(countOutliers(file)), percent(rate(file))])} />
      {countOutliers(result) > 0 && <details>
        <summary>{text('View outlier records', 'Xem bản ghi ngoại lệ')}</summary>
        <DetailTable datasetId={datasetId} fileId={fileId} job={job} text={text} number={number} />
      </details>}
      {result.valid > 0 && <ul>
        <li>{number(countOutliers(result))} {text('potential outliers', 'ngoại lệ tiềm năng')} ({percent(rate(result))}): {number(result.below)}
          {' '}{text('below and', 'dưới ngưỡng và')} {number(result.above)} {text('above.', 'trên ngưỡng.')}</li>
        {ranked.length > 1 && <li>{text('Highest file rate', 'Tệp có tỷ lệ cao nhất')}: {ranked[0].filename} ({percent(rate(ranked[0]))}).
          {' '}{text('Range across files', 'Khoảng tỷ lệ giữa các tệp')}: {percent(rate(ranked.at(-1)))} – {percent(rate(ranked[0]))}.</li>}
        <li>{text('Unusual values may reflect actual driving, such as braking or rapid acceleration. No observations were removed.',
          'Giá trị bất thường có thể phản ánh giao thông thực, như phanh gấp hoặc tăng tốc nhanh. Không có quan sát nào bị xóa.')}</li>
      </ul>}
    </section>
  </>
}
