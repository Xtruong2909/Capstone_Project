import { useState } from 'react'
import {
  Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'

const colors = ['#2563eb', '#0891b2', '#16a34a', '#9333ea', '#ea580c', '#db2777', '#475569']
const metrics = [
  ['count', 'Count', 'Số quan sát hợp lệ', 'Number of values used', 'Số giá trị dùng để tính thống kê'],
  ['min', 'Min', 'Nhỏ nhất', 'Smallest observed value', 'Giá trị nhỏ nhất quan sát được'],
  ['max', 'Max', 'Lớn nhất', 'Largest observed value', 'Giá trị lớn nhất quan sát được'],
  ['mean', 'Mean', 'Trung bình', 'Arithmetic mean', 'Trung bình cộng'],
  ['median', 'Median', 'Trung vị', '50th percentile', 'Phân vị 50%'],
  ['std', 'Std', 'Độ lệch chuẩn', 'Population standard deviation', 'Độ lệch chuẩn tổng thể'],
  ['q1', 'Q1', 'Q1', '25th percentile', 'Phân vị 25%'],
  ['q3', 'Q3', 'Q3', '75th percentile', 'Phân vị 75%'],
  ['iqr', 'IQR', 'IQR', 'Q3 minus Q1', 'Q3 trừ Q1'],
  ['skewness', 'Skewness', 'Độ lệch', 'Third standardized moment; positive means a right tail', 'Mô-men chuẩn hóa bậc ba; dương là lệch phải'],
]

function BoxPlot({ series, unit, number, text }) {
  const populated = series.filter((item) => item.count)
  if (!populated.length) return null
  const low = Math.min(...populated.map((item) => item.min))
  const high = Math.max(...populated.map((item) => item.max))
  const y = (value) => high === low ? 141 : 242 - 202 * (value - low) / (high - low)
  const width = 84 + populated.length * 160
  const ticks = high === low ? [low] : Array.from({ length: 5 }, (_, i) => low + i * (high - low) / 4)
  return <figure className="sci-uv__box">
    <figcaption>{text('Box plots by scope', 'Biểu đồ hộp theo phạm vi')} · {unit}</figcaption>
    <div className="sci-uv__box-scroll"><svg width={width} height="292" viewBox={`0 0 ${width} 292`} role="img"
      aria-label={text('Side-by-side box plots by scope, common value scale', 'Biểu đồ hộp cạnh nhau theo phạm vi, cùng thang giá trị')}>
      {ticks.map((value) => <g key={value}>
        <line x1="76" x2={width - 10} y1={y(value)} y2={y(value)} stroke="#e2e8f0" />
        <text x="70" y={y(value) + 4} textAnchor="end">{number(value)}</text>
      </g>)}
      <text x="14" y="18">{unit}</text>
      {populated.map((item, index) => {
        const x = 156 + index * 160
        const color = colors[index % colors.length]
        return <g key={index}>
          <title>{`${item.label}: Q1 ${number(item.q1)}, ${text('median', 'trung vị')} ${number(item.median)}, Q3 ${number(item.q3)}`}</title>
          <text x={x} y="269" textAnchor="middle">{item.label.length > 22 ? `${item.label.slice(0, 21)}…` : item.label}</text>
          <line x1={x} x2={x} y1={y(item.whisker_low)} y2={y(item.whisker_high)} stroke={color} strokeWidth="2" />
          {[item.whisker_low, item.whisker_high].map((value, i) =>
            <line key={i} x1={x - 10} x2={x + 10} y1={y(value)} y2={y(value)} stroke={color} />)}
          <rect x={x - 20} y={y(item.q3)} width="40" height={Math.max(1, y(item.q1) - y(item.q3))} fill={color} fillOpacity=".22" stroke={color} />
          <line x1={x - 20} x2={x + 20} y1={y(item.median)} y2={y(item.median)} stroke={color} strokeWidth="2" />
          {item.outside_values.map((v) => <circle key={v} cx={x} cy={y(v)} r="3" fill={color}><title>{`${number(v)} ${unit}`}</title></circle>)}
        </g>
      })}
      <text x="70" y="286">{text('Scope', 'Phạm vi')}</text>
    </svg></div>
    <small>{text('Potential outliers: 1.5 × IQR rule; up to 80 distinct values shown per scope. No values removed.',
      'Điểm có thể là ngoại lệ: quy tắc 1,5 × IQR; hiển thị tối đa 80 giá trị phân biệt mỗi phạm vi. Không loại bỏ dữ liệu.')}</small>
  </figure>
}

function SeriesChart({ data, series, xLabel, yLabel, valueLabel, number }) {
  return <div className="sci-uv__chart">
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{ left: 30, right: 12, bottom: 28, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="label" minTickGap={24} label={{ value: xLabel, position: 'insideBottom', offset: -15 }} />
        <YAxis tickFormatter={number} label={{ value: yLabel, angle: -90, position: 'insideLeft' }} />
        <Tooltip formatter={(value) => `${number(value)} ${valueLabel || ''}`} />
        {series.length > 1 && <Legend verticalAlign="top" />}
        {series.map((name, index) => <Bar key={index} dataKey={`s${index}`} name={name}
          fill={colors[index % colors.length]} isAnimationActive={false} />)}
      </BarChart>
    </ResponsiveContainer>
  </div>
}

export default function UnivariateResults({ result, text, number }) {
  const [percent, setPercent] = useState(result.series.length > 1)
  const numeric = result.kind === 'numeric'
  const comparison = result.series.length > 1
  const unit = result.column.unit || text('Unit unknown', 'Chưa xác định đơn vị')
  const labels = result.series.map((item) => item.label)
  const recordUnit = text("records", "bản ghi")
  const categories = result.kind === 'category' || result.kind === 'quality'
  const hasData = result.series.some((item) => item.count > 0)
  const histogram = (result.histogram?.bins || []).map((bin, index) => {
    const row = { label: bin.from === bin.to ? number(bin.from) : `${number(bin.from)} – ${number(bin.to)}` }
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
  return <>
    <section className="sci-eda__section">
      <h3>2. {text('Descriptive statistics', 'Thống kê mô tả')}</h3>
      <p>{result.column.name} · {text('Raw observation records', 'Bản ghi quan sát gốc')}{numeric ? ' · ' + unit : ''}
        {result.column.components && ` · ${text('Derived', 'Biến tính toán')}: ${result.column.components.join(' + ')}`}</p>
      {!hasData && <p role="status">{text('No valid observations for this configuration.', 'Không có quan sát hợp lệ cho cấu hình này.')}</p>}
      {hasData && numeric && (comparison
        ? <div className="sci-table-wrap"><table className="sci-table"><thead><tr>
          <th scope="col">{text('Scope', 'Phạm vi')}</th>
          {metrics.map(([id, en, vi, help, helpVi]) => <th key={id} scope="col" title={text(help, helpVi)}>{text(en, vi)}</th>)}
        </tr></thead><tbody>{result.series.map((item, index) => <tr key={index}><th scope="row">{item.label}</th>
          {metrics.map(([id]) => <td key={id}>{number(item[id])}</td>)}</tr>)}</tbody></table></div>
        : <dl className="sci-eda__overview">{metrics.map(([id, en, vi, help, helpVi]) =>
          <div key={id}><dt title={text(help, helpVi)}>{text(en, vi)}</dt><dd>{number(result.series[0][id])}</dd></div>)}</dl>)}
      {hasData && !numeric && result.series.map((item, index) => <div key={index}>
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
    </section>
    {hasData && (numeric || categories) && <section className="sci-eda__section">
      <h3>3. {text('Data visualization', 'Trực quan hóa dữ liệu')}</h3>
      <h4>{numeric ? text('Histogram with shared bins', 'Histogram dùng chung khoảng chia') : text('Group bar chart', 'Biểu đồ cột theo nhóm')}</h4>
      <p>{labels.join(' · ')}</p>
      <label className="sci-uv__toggle"><input type="checkbox" checked={percent} onChange={(event) => setPercent(event.target.checked)} />
        {text('Use percentage', 'Hiển thị theo tỷ lệ phần trăm')}</label>
      <SeriesChart data={numeric ? histogram : groupBars} series={labels} xLabel={numeric ? unitsLabel : text('Group', 'Nhóm')}
        yLabel={percent ? '%' : recordUnit} valueLabel={percent ? '%' : recordUnit} number={number} />
      {numeric && <BoxPlot series={result.series} unit={unit} text={text} number={number} />}
    </section>}
    {hasData && <section className="sci-eda__section">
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
