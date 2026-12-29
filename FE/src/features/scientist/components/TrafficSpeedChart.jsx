import { useId } from 'react'
import { Area, AreaChart, CartesianGrid, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { formatRecordingDateTime, formatRecordingTime } from '../utils/formatters'

const formatSpeed = (value) => Number.isFinite(value)
  ? `${value.toLocaleString('vi-VN', { maximumFractionDigits: 2 })} km/h` : '—'

function SpeedTooltip({ active, payload, dateTimeFormatter }) {
  const row = payload?.[0]?.payload
  if (!active || !Number.isFinite(row?.speed)) return null
  return <div className="flow-speed-tooltip">
    <time>{dateTimeFormatter(row.timestamp)}</time>
    <strong>{formatSpeed(row.speed)}</strong>
    <span>{row.samples} lượt có vận tốc hợp lệ</span>
  </div>
}

export default function TrafficSpeedChart({ rows, summary, timeFormatter = formatRecordingTime,
  dateTimeFormatter = formatRecordingDateTime, minuteLabel }) {
  const gradientId = useId()
  const data = rows.map((row) => ({ timestamp: row.timestamp,
    speed: Number.isFinite(row.displayedSpeed) ? row.displayedSpeed : null,
    samples: row.displayedSpeedSamples, minute: row.minute, endMinute: row.endMinute }))
  const speeds = data.filter((row) => row.speed != null).map((row) => row.speed)
  const start = data[0]?.minute
  const end = data.at(-1)?.endMinute ?? data.at(-1)?.minute
  const realTime = minuteLabel && Number.isFinite(start) && end > start
  const chartTicks = realTime ? [...new Set([0, .25, .5, .75, 1].map((part) => Math.round(start + part * (end - start))))] : undefined
  return <section className="flow-speed-chart" aria-label="Vận tốc trung bình qua đường đếm">
    <header className="flow-speed-chart__header">
      <div><h2>Vận tốc trung bình</h2><p>Qua đường A–B · Cả hai chiều</p></div>
      <div className="flow-speed-chart__average"><span>Trung bình theo lượt</span><strong>{formatSpeed(summary.meanSpeed)}</strong><small>{summary.speedSamples} lượt hợp lệ</small></div>
    </header>
    {speeds.length ? <div className="flow-speed-chart__plot">
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <AreaChart data={data} margin={{ top: 16, right: 14, bottom: 6, left: 0 }} accessibilityLayer>
          <defs><linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#245fe0" stopOpacity={0.16} /><stop offset="100%" stopColor="#245fe0" stopOpacity={0.01} /></linearGradient></defs>
          <CartesianGrid vertical={false} stroke="#dce6f3" strokeDasharray="4 5" />
          <XAxis dataKey={realTime ? 'minute' : 'timestamp'} type={realTime ? 'number' : 'category'}
            domain={realTime ? [start, end] : undefined} ticks={chartTicks}
            tickFormatter={(value) => realTime ? minuteLabel(value) : timeFormatter(value)}
            axisLine={false} tickLine={false} tick={{ fill: '#63758c', fontSize: 12 }} minTickGap={48} tickMargin={12} interval="preserveStartEnd" />
          <YAxis width={44} axisLine={false} tickLine={false} tick={{ fill: '#63758c', fontSize: 12 }} tickCount={4} allowDecimals={false} domain={[(minimum) => Math.max(0, Math.floor(minimum-2)), (maximum) => Math.ceil(maximum+2)]} />
          <Tooltip content={<SpeedTooltip dateTimeFormatter={dateTimeFormatter} />} cursor={{ stroke: '#8baeea', strokeDasharray: '4 4' }} />
          {realTime && data.map((row, index) => row.speed == null && <ReferenceArea key={row.minute}
            x1={Math.max(start, row.minute - .5)}
            x2={Math.min(end, (data[index + 1]?.minute ?? end + 1) - .5)}
            fill="#edf2f7" fillOpacity={1} stroke="none" />)}
          <Area type="linear" dataKey="speed" name="Vận tốc trung bình" stroke="#245fe0" strokeWidth={2.5} fill={`url(#${gradientId})`} dot={{ r: 3, fill: '#fff', strokeWidth: 2 }} activeDot={{ r: 5, stroke: '#fff', strokeWidth: 2 }} connectNulls={false} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div> : <div className="flow-speed-chart__empty" role="status">Chưa có vận tốc hợp lệ cho đường đếm này.</div>}
    <footer className="flow-speed-chart__footer"><span>Mỗi điểm là vận tốc TB trong một phút.</span><div><span>Thấp nhất/phút <b>{speeds.length ? formatSpeed(Math.min(...speeds)) : '—'}</b></span><span>Cao nhất/phút <b>{speeds.length ? formatSpeed(Math.max(...speeds)) : '—'}</b></span></div></footer>
  </section>
}
