import { Bar, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { duration } from './TrafficLagSampleDetail'

export const EVAL_MODELS = { ha: 'Historical Average', per: 'Persistence', rf: 'Random Forest', xgb: 'XGBoost', lgbm: 'LightGBM' }
export const BASELINES = ['ha', 'per']
const COLORS = { ha: '#8b5cf6', per: '#be185d', rf: '#2563eb', xgb: '#047857', lgbm: '#c2410c', actual: '#172c46' }

function Plot({ children, rows, label, x = 'label', timeline = false, timeZone = 'Europe/Athens' }) {
  const clock = new Intl.DateTimeFormat('vi-VN', { timeZone, timeStyle: 'medium' })
  return <div className="sci-evaluation-chart" role="region" aria-label={label}>
    <ResponsiveContainer width="100%" height={300}>
      <ComposedChart data={rows} margin={{ top: 12, right: 24, left: 12, bottom: 8 }}>
        <CartesianGrid stroke="#e0e8f2" vertical={false} />
        {timeline
          ? <XAxis dataKey={x} type="number" domain={['dataMin', 'dataMax']} tickFormatter={value => clock.format(value)} />
          : <XAxis dataKey={x} />}
        <YAxis width={64} label={{ value: 'xe/phút', angle: -90, position: 'insideLeft' }} />
        <Tooltip labelFormatter={timeline ? value => clock.format(value) : undefined} />
        <Legend />
        {children}
      </ComposedChart>
    </ResponsiveContainer>
  </div>
}

export function ResolutionChart({ rows, widths, metric, fair }) {
  const data = widths.map(width => ({ label: duration(width), ...Object.fromEntries(rows.filter(row => row.resolution === width)
    .map(row => [row.model, row[metric]])) }))
  const models = Object.keys(EVAL_MODELS).filter(model => rows.some(row => row.model === model && row.resolution !== null))
  return <Plot rows={data} label="Biểu đồ cột theo độ phân giải">
    {models.map(model => <Bar key={model} dataKey={model} name={EVAL_MODELS[model]} fill={COLORS[model]} />)}
    {fair && BASELINES.map(model => {
      const value = rows.find(row => row.model === model)?.[metric]
      return value == null ? null : <ReferenceLine key={model} y={value} ifOverflow="extendDomain" stroke={COLORS[model]} strokeDasharray="5 4"
        label={{ value: EVAL_MODELS[model], position: 'insideTopRight', fill: COLORS[model] }} />
    })}
  </Plot>
}

export function HorizonChart({ rows, horizons, metric }) {
  const data = horizons.map(horizon => ({ label: duration(horizon), ...Object.fromEntries(rows.filter(row => row.horizon === horizon)
    .map(row => [row.model, row[metric]])) }))
  return <Plot rows={data} label="Biểu đồ đường theo Horizon">
    {Object.keys(EVAL_MODELS).filter(model => rows.some(row => row.model === model)).map(model =>
      <Line key={model} dataKey={model} name={EVAL_MODELS[model]} stroke={COLORS[model]} strokeWidth={2} connectNulls={false} />)}
  </Plot>
}

export function PredictionChart({ rows, session, stride, timeZone }) {
  const values = new Map()
  for (const result of rows) {
    for (const sample of result.errors) {
      if (sample.session_id !== session) continue
      const time = Date.parse(sample.prediction_time)
      const point = values.get(time) ?? { time, actual: sample.actual }
      point[result.model] = sample.predicted
      values.set(time, point)
    }
  }
  const sorted = [...values.values()].sort((a, b) => a.time - b.time)
  const data = sorted.flatMap((row, index) => index > 0 && row.time - sorted[index - 1].time > stride * 1000
    ? [{ time: sorted[index - 1].time + stride * 1000 }, row] : [row])
  if (!data.length) return <p>Chưa có dữ liệu cho phiên ghi và Horizon đã chọn.</p>
  return <Plot rows={data} label="Lưu lượng thực tế và dự báo trong phiên" x="time" timeline timeZone={timeZone}>
    <Line dataKey="actual" name="Thực tế" stroke={COLORS.actual} strokeWidth={3} connectNulls={false} dot={false} />
    {rows.map(({ model }) => <Line key={model} dataKey={model} name={EVAL_MODELS[model]} stroke={COLORS[model]}
      strokeWidth={2} connectNulls={false} dot={false} />)}
  </Plot>
}
