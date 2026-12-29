import { useId, useState } from 'react'
import { Info } from 'lucide-react'
import EdaMethods from '../components/EdaMethods'
import {
  Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'

const colors = ['#2563eb', '#0891b2', '#16a34a', '#9333ea', '#ea580c', '#db2777', '#475569']
const metrics = [
  ['count', 'Count', 'Số quan sát hợp lệ', 'Count the values used for this variable, excluding missing and invalid values.', 'Đếm số giá trị được dùng để tính. Không tính giá trị thiếu hoặc không hợp lệ.'],
  ['min', 'Min', 'Nhỏ nhất', 'Take the smallest valid value.', 'Lấy giá trị nhỏ nhất trong các giá trị hợp lệ.'],
  ['max', 'Max', 'Lớn nhất', 'Take the largest valid value.', 'Lấy giá trị lớn nhất trong các giá trị hợp lệ.'],
  ['mean', 'Mean', 'Trung bình', 'Add all valid values, then divide by their count.', 'Cộng các giá trị hợp lệ rồi chia cho số giá trị đã cộng.'],
  ['median', 'Median', 'Trung vị', 'Sort the values and take the middle one. If there are two in the middle, average them.', 'Xếp từ nhỏ đến lớn rồi lấy giá trị ở giữa. Nếu có hai giá trị ở giữa thì lấy trung bình của hai giá trị đó.'],
  ['std', 'Std', 'Độ lệch chuẩn', 'Subtract the mean from each value, square the differences, average them, then take the square root.', 'Lấy từng giá trị trừ số trung bình, bình phương các chênh lệch, lấy trung bình rồi căn bậc hai. Số càng lớn thì dữ liệu càng phân tán.'],
  ['q1', 'Q1', 'Q1', 'Sort the values and find the 25% position. If it falls between two values, interpolate between them.', 'Xếp từ nhỏ đến lớn rồi tìm mốc 25%. Nếu mốc nằm giữa hai giá trị, lấy theo vị trí giữa hai giá trị đó.'],
  ['q3', 'Q3', 'Q3', 'Sort the values and find the 75% position. If it falls between two values, interpolate between them.', 'Xếp từ nhỏ đến lớn rồi tìm mốc 75%. Nếu mốc nằm giữa hai giá trị, lấy theo vị trí giữa hai giá trị đó.'],
  ['iqr', 'IQR', 'IQR', 'Subtract Q1 from Q3 to get the width of the middle half of the data.', 'Lấy Q3 trừ Q1 để biết 50% dữ liệu ở giữa trải rộng bao nhiêu.'],
  ['skewness', 'Skewness', 'Độ lệch', 'Average the cubes of the differences from the mean after dividing each difference by the standard deviation. A positive value indicates a longer right tail.', 'Lấy từng giá trị trừ trung bình rồi chia cho độ lệch chuẩn. Lập phương các kết quả và lấy trung bình. Số dương cho thấy dữ liệu kéo dài về phía giá trị lớn.'],
]

function MetricInfo({ label, explanation, text }) {
  const id = useId()
  return <span className="sci-uv__metric-info">
    <button type="button" aria-label={`${text('How to calculate', 'Cách tính')}: ${label}`} aria-describedby={id}>
      <Info size={15} aria-hidden="true" />
    </button>
    <span id={id} role="tooltip">{explanation}</span>
  </span>
}

function BoxPlot({ series, unit, number, text }) {
  const [fullRange, setFullRange] = useState(false)
  const populated = series.filter((item) => item.count)
  if (!populated.length) return null
  const min = Math.min(...populated.map((item) => fullRange ? item.min : item.whisker_low ?? item.q1))
  const max = Math.max(...populated.map((item) => fullRange ? item.max : item.whisker_high ?? item.q3))
  const padding = min === max ? Math.max(Math.abs(min) * .02, .001) : (max - min) * .08
  const low = min - padding
  const high = max + padding
  const y = (value) => 234 - 194 * (value - low) / (high - low)
  const width = Math.max(480, 100 + populated.length * 150)
  const ticks = Array.from({ length: 5 }, (_, i) => low + i * (high - low) / 4)
  const visible = (value) => value >= low && value <= high
  const hidden = populated.reduce((sum, item) => sum + item.outside_values.filter((value) => !visible(value)).length, 0)
  return <figure className="sci-uv__box">
    <div className="sci-uv__box-header">
      <figcaption>{text('Box plots by scope', 'Biểu đồ hộp theo phạm vi')} · {unit}</figcaption>
      <label className="sci-uv__toggle">
        <input type="checkbox" checked={fullRange} onChange={(event) => setFullRange(event.target.checked)} />
        {text('Show full range', 'Xem toàn dải giá trị')}
      </label>
    </div>
    <div className="sci-uv__box-scroll"><svg width={width} height="292" viewBox={`0 0 ${width} 292`} role="img"
      aria-label={text('Side-by-side box plots by scope, common value scale', 'Biểu đồ hộp cạnh nhau theo phạm vi, cùng thang giá trị')}>
      {ticks.map((value) => <g key={value}>
        <line x1="76" x2={width - 10} y1={y(value)} y2={y(value)} stroke="#e2e8f0" />
        <text x="70" y={y(value) + 4} textAnchor="end">{number(value)}</text>
      </g>)}
      {populated.map((item, index) => {
        const x = 76 + (width - 86) * (index + .5) / populated.length
        const color = colors[index % colors.length]
        const whiskers = [item.whisker_low ?? item.q1, item.whisker_high ?? item.q3]
        return <g key={index}>
          <title>{`${item.label}: Q1 ${number(item.q1)}, ${text('median', 'trung vị')} ${number(item.median)}, Q3 ${number(item.q3)}`}</title>
          <text x={x} y="269" textAnchor="middle">{item.label.length > 22 ? `${item.label.slice(0, 21)}…` : item.label}</text>
          <line x1={x} x2={x} y1={y(whiskers[0])} y2={y(whiskers[1])} stroke={color} strokeWidth="2" />
          {whiskers.map((value, i) =>
            <line key={i} x1={x - 14} x2={x + 14} y1={y(value)} y2={y(value)} stroke={color} />)}
          <rect x={x - 32} y={y(item.q3)} width="64" height={Math.max(1, y(item.q1) - y(item.q3))} fill={color} fillOpacity=".19" stroke={color} />
          <line x1={x - 32} x2={x + 32} y1={y(item.median)} y2={y(item.median)} stroke={color} strokeWidth="3" />
          {item.outside_values.filter(visible).map((v) => <circle key={v} cx={x} cy={y(v)} r="3" fill={color} fillOpacity=".55">
            <title>{`${number(v)} ${unit}`}</title></circle>)}
        </g>
      })}
    </svg></div>
    {hidden > 0 && <small className="sci-uv__box-note">{text(
      `${number(hidden)} displayed outlier points are outside this view. Enable full range to see them.`,
      `Có ${number(hidden)} điểm ngoại lệ minh họa nằm ngoài khung. Bật “Xem toàn dải giá trị” để xem.`,
    )}</small>}
    <small>{text('Potential outliers: 1.5 × IQR rule; up to 80 distinct values shown per scope. No values removed.',
      'Điểm có thể là ngoại lệ: quy tắc 1,5 × IQR; hiển thị tối đa 80 giá trị phân biệt mỗi phạm vi. Không loại bỏ dữ liệu.')}</small>
  </figure>
}

function SeriesChart({ data, series, xLabel, yLabel, valueLabel, number, locale, compressed }) {
  const compact = new Intl.NumberFormat(locale, { notation: 'compact', maximumFractionDigits: 1 })
  const chartData = compressed ? data.map((row) => {
    const display = { ...row, original: row }
    series.forEach((_, index) => { display[`s${index}`] = Math.sqrt(row[`s${index}`]) })
    return display
  }) : data
  return <div className="sci-uv__chart sci-uv__distribution">
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={chartData} margin={{ left: 8, right: 18, bottom: 24, top: 12 }} accessibilityLayer>
        <CartesianGrid stroke="#dde6f1" strokeDasharray="3 4" vertical={false} />
        <XAxis dataKey="label" minTickGap={28} tick={{ fontSize: 12, fill: '#475569' }}
          tickFormatter={(label) => data[0]?.interval ? data[Number(label.slice(4))]?.tick ?? label : label}
          label={{ value: xLabel, position: 'insideBottom', offset: -13, fill: '#475569' }} />
        <YAxis width={82} tick={{ fontSize: 12, fill: '#475569' }} tickCount={5}
          tickFormatter={(value) => {
            const raw = compressed ? value ** 2 : value
            return valueLabel === '%' ? `${number(raw)}%` : compact.format(raw)
          }} />
        <Tooltip
          cursor={{ fill: '#2563eb', fillOpacity: .08 }}
          contentStyle={{ border: '1px solid #dbe5f2', borderRadius: '.65rem', boxShadow: '0 4px 18px #1e3a5f1a' }}
          labelFormatter={(label, items) => items?.[0]?.payload?.interval ?? label}
          formatter={(value, name, item) => [
            `${number(item.payload?.original?.[item.dataKey] ?? value)}${valueLabel === '%' ? '%' : ` ${valueLabel}`}`, name,
          ]} />
        {series.length > 1 && <Legend verticalAlign="top" />}
        {series.map((name, index) => <Bar key={index} dataKey={`s${index}`} name={name}
          fill={colors[index % colors.length]} radius={[3, 3, 0, 0]} isAnimationActive={false} />)}
      </BarChart>
    </ResponsiveContainer>
    <span className="sci-uv__axis-caption">{yLabel}</span>
  </div>
}

export default function UnivariateResults({ result, text, number }) {
  const [percent, setPercent] = useState(result.series.length > 1)
  const [compressed, setCompressed] = useState(false)
  const numeric = result.kind === 'numeric'
  const observationUnit = result.column.observation_unit
  const vehicleBased = observationUnit === 'vehicle'
  const vehicleTypes = vehicleBased && result.kind === 'category'
  const shownMetrics = observationUnit ? metrics.slice(0, 8) : metrics
  const comparison = result.series.length > 1
  const unit = result.column.unit || text('Unit unknown', 'Chưa xác định đơn vị')
  const labels = result.series.map((item) => item.label)
  const recordUnit = vehicleBased ? text('vehicles', 'xe') : text('records', 'bản ghi')
  const categories = result.kind === 'category' || result.kind === 'quality'
  const hasData = result.series.some((item) => item.count > 0)
  const histogram = (result.histogram?.bins || []).map((bin, index) => {
    const row = {
      label: `bin:${index}`, tick: number(bin.from / 2 + bin.to / 2),
      interval: bin.from === bin.to ? number(bin.from) : `${number(bin.from)} – ${number(bin.to)}`,
    }
    result.series.forEach((item, i) => {
      const count = result.histogram.counts[i][index]
      row[`s${i}`] = percent ? (item.count ? count * 100 / item.count : 0) : count
    })
    return row
  })
  const groups = [...new Set(result.series.flatMap((item) => (item.groups || []).map((group) => group.value)))]
  const groupBars = groups.map((label) => {
    const row = { label }
    result.series.forEach((item, i) => {
      const group = item.groups.find((entry) => entry.value === label)
      row[`s${i}`] = group ? (percent ? group.percent : group.count) : item.truncated ? null : 0
    })
    return row
  })
  const populated = result.series.filter((item) => item.count)
  const means = populated.map((item) => item.mean)
  const unitsLabel = numeric ? unit : text('Observations', 'Quan sát')
  const sample = populated[0]
  const category = sample?.groups?.[0]
  return <>
    <section className="sci-eda__section">
      <h3>2. {text('Descriptive statistics', 'Thống kê mô tả')}</h3>
      <p>{result.column.name} · {vehicleBased ? text('One value per vehicle per recording', 'Một giá trị mỗi xe trong từng phiên')
        : text('Raw observation records', 'Bản ghi quan sát gốc')}{numeric ? ' · ' + unit : ''}
        {result.column.components && ` · ${text('Derived', 'Biến tính toán')}: ${result.column.components.join(' + ')}`}</p>
      {!hasData && <p role="status">{text('No valid observations for this configuration.', 'Không có quan sát hợp lệ cho cấu hình này.')}</p>}
      {hasData && numeric && (comparison
        ? <div className="sci-table-wrap"><table className="sci-table"><thead><tr>
          <th scope="col">{text('Scope', 'Phạm vi')}</th>
          {shownMetrics.map(([id, en, vi, help, helpVi]) => <th key={id} scope="col" title={text(help, helpVi)}>{text(en, vi)}</th>)}
        </tr></thead><tbody>{result.series.map((item, index) => <tr key={index}><th scope="row">{item.label}</th>
          {shownMetrics.map(([id]) => <td key={id}>{number(item[id])}</td>)}</tr>)}</tbody></table></div>
        : <dl className="sci-eda__overview">{shownMetrics.map(([id, en, vi, help, helpVi]) =>
          <div key={id}><dt className="sci-uv__metric-label">{text(en, vi)}
            <MetricInfo label={text(en, vi)} text={text} explanation={id === 'count' && vehicleBased
              ? text('Count each vehicle with a valid value once per recording. The same ID in another recording counts separately.',
                'Đếm mỗi xe có giá trị hợp lệ một lần trong từng phiên. Xe trùng mã ở phiên khác vẫn được tính riêng.')
              : text(help, helpVi)} />
          </dt><dd>{number(result.series[0][id])}</dd></div>)}</dl>)}
      {vehicleTypes && result.series.map((item, index) => <div key={index}>
        <h4>{item.label}</h4>
        <p>{text('Total vehicles', 'Tổng số phương tiện')}: {number(item.count)} · {text('Vehicle types', 'Số loại phương tiện')}: {number(item.category_count)}</p>
        {item.groups.length > 0 && <div className="sci-table-wrap"><table className="sci-table"><thead><tr>
          <th scope="col">{text('Vehicle type', 'Loại phương tiện')}</th>
          <th scope="col">{text('Vehicle count', 'Số phương tiện')}</th>
          <th scope="col">{text('Share of classified vehicles', 'Tỷ lệ trong số xe có loại')}</th>
        </tr></thead><tbody>{item.groups.map((group) => <tr key={group.value}>
          <td>{group.value}</td><td>{number(group.count)}</td><td>{number(group.percent)}%</td>
        </tr>)}</tbody></table></div>}
      </div>)}
      {hasData && !numeric && !vehicleTypes && result.series.map((item, index) => <div key={index}>
        <h4>{item.label}</h4>
        <p>{number(item.count)} {recordUnit}
          {result.kind === 'identifier' && ` · ${text('Distinct tracks', 'Quỹ đạo phân biệt')}: ${number(item.distinct_tracks)}`}</p>
        {item.groups?.length > 0 && <details><summary>{text('Group counts and shares', 'Số lượng và tỷ lệ từng nhóm')}</summary>
          <div className="sci-table-wrap"><table className="sci-table"><thead><tr>
            {[text('Group', 'Nhóm'), text('Records', 'Bản ghi'), text('Share of records', 'Tỷ lệ bản ghi'), text('Distinct tracks', 'Quỹ đạo phân biệt')]
              .map((label) => <th key={label} scope="col">{label}</th>)}
          </tr></thead><tbody>{item.groups.map((group) => <tr key={group.value}>
            <td>{group.value}</td><td>{number(group.count)}</td><td>{number(group.percent)}%</td><td>{number(group.tracks)}</td>
          </tr>)}</tbody></table></div>
          {item.truncated && <small>{text('Top 50 by record count; percentages use all valid records.', '50 nhóm có nhiều bản ghi nhất; tỷ lệ tính trên mọi bản ghi hợp lệ.')}</small>}
        </details>}
      </div>)}
      {(numeric || categories) && <EdaMethods step={2} text={text} items={numeric ? [
        [text('Mean and population standard deviation', 'Trung bình và độ lệch chuẩn tổng thể'),
          'μ = Σ xᵢ / n\nσ = √[Σ (xᵢ − μ)² / n]',
          text('xᵢ is a valid value; n is the number of values. Each distance from the mean is squared before averaging.',
            'xᵢ là giá trị hợp lệ; n là số giá trị. Độ lệch so với trung bình được bình phương trước khi lấy trung bình.'),
          sample ? `${sample.label}\nn = ${number(sample.count)} · μ = ${number(sample.mean)} ${unit} · σ = ${number(sample.std)} ${unit}` : null],
        [text('Quartiles and interquartile range', 'Tứ phân vị và khoảng tứ phân vị'), 'Q1 = P₂₅; Q2 = P₅₀; Q3 = P₇₅\nIQR = Q3 − Q1',
          text('P is a percentile from the sorted values; Q2 is the median. The box spans Q1 to Q3.',
            'P là phân vị sau khi sắp xếp dữ liệu; Q2 là trung vị. Hộp trải từ Q1 tới Q3.'),
          sample ? `IQR = ${number(sample.q3)} − ${number(sample.q1)} ≈ ${number(sample.iqr ?? (sample.q3 - sample.q1))} ${unit}` : null],
      ] : [
        [text('Category share', 'Tỷ lệ theo loại'), 'p = (nᵢ / n) × 100%',
          vehicleTypes ? text('nᵢ is the vehicle count for the selected type; n counts only classified vehicles.',
            'nᵢ là số xe thuộc loại đang xét; n chỉ đếm xe có thông tin loại hợp lệ.')
            : text('nᵢ is the valid record count in the category; n is the total valid count.',
              'nᵢ là số bản ghi hợp lệ của nhóm; n là tổng số bản ghi hợp lệ.'),
          category && !sample.truncated ? `${sample.label} · ${category.value}\np = (${number(category.count)} / ${number(vehicleTypes
            ? sample.groups.reduce((sum, group) => sum + group.count, 0) : sample.count)}) × 100% ≈ ${number(category.percent)}%` : null],
      ]} />}
    </section>
    {hasData && (numeric || (categories && (!vehicleTypes || groups.length > 0))) && <section className="sci-eda__section">
      <h3>3. {text('Data visualization', 'Trực quan hóa dữ liệu')}</h3>
      <h4>{numeric ? text('Histogram with shared bins', 'Histogram dùng chung khoảng chia') : text('Group bar chart', 'Biểu đồ cột theo nhóm')}</h4>
      <p>{labels.join(' · ')}</p>
      <div className="sci-uv__actions">
        <label className="sci-uv__toggle"><input type="checkbox" checked={percent} onChange={(event) => setPercent(event.target.checked)} />
          {text('Use percentage', 'Hiển thị theo tỷ lệ phần trăm')}</label>
        {numeric && <label className="sci-uv__toggle"><input type="checkbox" checked={compressed}
          onChange={(event) => setCompressed(event.target.checked)} />
          {text('Highlight low counts (square-root scale)', 'Làm rõ cột nhỏ (thang căn bậc hai)')}</label>}
      </div>
      <SeriesChart data={numeric ? histogram : groupBars} series={labels} xLabel={numeric ? unitsLabel : text('Group', 'Nhóm')}
        yLabel={vehicleTypes && percent ? text('Share of classified vehicles (%)', 'Tỷ lệ trong số xe có loại (%)')
          : vehicleBased ? (percent ? text('Share of vehicles (%)', 'Tỷ lệ phương tiện (%)') : text('Vehicle count', 'Số phương tiện'))
            : percent ? text('Share of records (%)', 'Tỷ lệ bản ghi (%)') : text('Record count', 'Số bản ghi')}
        valueLabel={percent ? '%' : recordUnit} number={number} locale={text('en-US', 'vi-VN')} compressed={numeric && compressed} />
      {numeric && <BoxPlot series={result.series} unit={unit} text={text} number={number} />}
    </section>}
    {hasData && !observationUnit && <section className="sci-eda__section">
      <h3>4. {text('Findings', 'Nhận xét kết quả')}</h3>
      {numeric ? <ul>{populated.map((item, i) => <li key={i}>
        <strong>{item.label}:</strong> {text('Middle 50%', '50% giá trị ở giữa')}: {number(item.q1)}–{number(item.q3)} {unit}; {text('standard deviation', 'độ lệch chuẩn')}: {number(item.std)}.
        {' '}{item.skewness == null ? text('Skewness is undefined.', 'Chưa xác định được độ lệch.') : item.skewness === 0
          ? text('Skewness equals zero.', 'Độ lệch bằng 0.')
          : item.skewness > 0 ? text('Positive skew (right tail).', 'Độ lệch dương (đuôi phải).') : text('Negative skew (left tail).', 'Độ lệch âm (đuôi trái).')}
        {' '}{number(item.outside_fences)} {text('outside Tukey fences.', 'nằm ngoài hàng rào Tukey.')}
      </li>)}</ul> : <ul>{populated.map((item, i) => <li key={i}><strong>{item.label}:</strong> {number(item.count)} {recordUnit}
        {item.groups?.length > 0 && ` · ${text('Most frequent group', 'Nhóm phổ biến nhất')}: ${item.groups[0].value} (${number(item.groups[0].percent)}%)`}.
      </li>)}</ul>}
      {numeric && means.length > 1 && <p>{text('Difference between the largest and smallest scope mean', 'Chênh lệch giữa trung bình lớn nhất và nhỏ nhất theo phạm vi')}: {number(Math.max(...means) - Math.min(...means))} {unit}.</p>}
    </section>}
  </>
}
