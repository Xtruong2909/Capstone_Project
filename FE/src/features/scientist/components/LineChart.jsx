import { useId, useMemo } from 'react'
import { useChartHover } from '../../../hooks/useChartHover'
import { formatRecordingDateTime, formatRecordingTime, formatTrafficFlow } from '../utils/formatters'

const WIDTH = 560
const HEIGHT = 195
const PAD = { top: 16, right: 18, bottom: 28, left: 46 }

/**
 * Clean dependency-free SVG line + area chart with data points and summary stats.
 * labels: string[] (x axis, ISO timestamps or text); values: (number|null)[]
 */
export default function LineChart({ title, unit, labels = [], values = [], color = '#1668e3', tickFormatter = formatTick,
  tooltipFormatter = formatTooltipTime, minutes, minuteLabel, endMinute }) {
  const gradId = useId()
  const isSpeed = /speed|tốc độ/i.test(title)

  const { linePath, areaPath, points, ticks, xLabels, gaps, min, max, avg, hasData } = useMemo(() => {
    const nums = values.filter((v) => typeof v === 'number' && Number.isFinite(v))
    if (nums.length === 0) return { hasData: false }

    const rawMin = Math.min(...nums)
    const rawMax = Math.max(...nums)
    const mean = nums.reduce((acc, v) => acc + v, 0) / nums.length

    let lo = rawMin
    let hi = rawMax
    if (lo === hi) {
      lo = Math.max(0, lo - 1)
      hi += 1
    } else {
      const margin = (hi - lo) * 0.08
      lo = Math.max(0, lo - margin)
      hi += margin
    }

    const innerW = WIDTH - PAD.left - PAD.right
    const innerH = HEIGHT - PAD.top - PAD.bottom
    const stepX = values.length > 1 ? innerW / (values.length - 1) : 0
    const firstMinute = minutes?.[0]
    const lastMinute = endMinute ?? minutes?.at(-1)
    const timeScale = minutes?.length === values.length && lastMinute > firstMinute
    const xAtMinute = (minute) => PAD.left + innerW * (minute - firstMinute) / (lastMinute - firstMinute)
    const toX = (i) => timeScale ? xAtMinute(minutes[i]) :
      values.length === 1 ? PAD.left + innerW / 2 : PAD.left + i * stepX
    const toY = (v) => PAD.top + innerH - ((v - lo) / (hi - lo)) * innerH
    const baselineY = PAD.top + innerH

    let d = ''
    let area = ''
    let segmentStart = null
    let lastValidX = null
    const pts = []
    const gaps = []

    values.forEach((v, i) => {
      const missing = typeof v !== 'number' || !Number.isFinite(v)
      if (timeScale && missing) {
        const left = Math.max(firstMinute, minutes[i] - .5)
        const right = Math.min(lastMinute, (minutes[i + 1] ?? lastMinute + 1) - .5)
        if (right > left) gaps.push({ x: xAtMinute(left), width: xAtMinute(right) - xAtMinute(left) })
      }
      if (missing || (timeScale && i > 0 && minutes[i] - minutes[i - 1] > 1)) {
        if (segmentStart !== null && lastValidX !== null) {
          area += `L${lastValidX.toFixed(1)},${baselineY.toFixed(1)} L${segmentStart.toFixed(1)},${baselineY.toFixed(1)} Z `
        }
        segmentStart = null
        lastValidX = null
        if (missing) return
      }
      const x = toX(i)
      const y = toY(v)
      pts.push({ x, y, v, label: labels[i] })
      if (segmentStart === null) {
        d += `M${x.toFixed(1)},${y.toFixed(1)} `
        area += `M${x.toFixed(1)},${y.toFixed(1)} `
        segmentStart = x
      } else {
        d += `L${x.toFixed(1)},${y.toFixed(1)} `
        area += `L${x.toFixed(1)},${y.toFixed(1)} `
      }
      lastValidX = x
    })

    if (segmentStart !== null && lastValidX !== null && pts.length > 1) {
      area += `L${lastValidX.toFixed(1)},${baselineY.toFixed(1)} L${segmentStart.toFixed(1)},${baselineY.toFixed(1)} Z`
    }

    const yTicks = [0, 0.5, 1].map((r) => {
      const val = lo + (hi - lo) * r
      return { y: toY(val), label: isSpeed ? val.toFixed(1) : formatTrafficFlow(val) }
    })

    const pickIdx = [0, Math.floor((labels.length - 1) / 2), labels.length - 1].filter(
      (v, i, arr) => v >= 0 && arr.indexOf(v) === i
    )
    const middleMinute = Math.floor((firstMinute + lastMinute) / 2)
    const xl = timeScale && minuteLabel
      ? [...new Set([firstMinute, middleMinute, lastMinute])].map((value) => ({ x: xAtMinute(value), label: minuteLabel(value) }))
      : pickIdx.map((i) => ({ x: toX(i), label: tickFormatter(labels[i]) }))

    return {
      linePath: d.trim(),
      areaPath: area.trim(),
      points: pts,
      ticks: yTicks,
      xLabels: xl,
      gaps,
      min: rawMin,
      max: rawMax,
      avg: mean,
      hasData: true,
    }
  }, [labels, values, isSpeed, tickFormatter, minutes, minuteLabel, endMinute])

  const { activePoint, hoverHandlers } = useChartHover(points, {
    left: PAD.left, right: WIDTH - PAD.right, top: PAD.top, bottom: HEIGHT - PAD.bottom,
  })
  const tooltipPosition = activePoint ? {
    left: `${(activePoint.x / WIDTH) * 100}%`,
    top: `${(activePoint.y / HEIGHT) * 100}%`,
    '--tooltip-shift-x': activePoint.x > WIDTH * 0.72 ? '-100%' : activePoint.x < WIDTH * 0.28 ? '0%' : '-50%',
    '--tooltip-shift-y': activePoint.y < HEIGHT * 0.48 ? '18px' : 'calc(-100% - 18px)',
  } : undefined

  return (
    <div className="sci-chart">
      <div className="sci-chart__head">
        <div>
          <b>{title}</b>
          {unit && <span>{unit}</span>}
        </div>
        {hasData && (
          <span className="sci-chart__badge" style={{ color, background: `${color}14` }}>
            Trung bình: {isSpeed ? avg.toFixed(1) : formatTrafficFlow(avg)}
          </span>
        )}
      </div>

      {!hasData ? (
        <div className="sci-chart__empty">No data points for selected range</div>
      ) : (
        <div className="sci-chart__plot">
          <svg
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            role="img"
            aria-label={`${title}. Dùng phím mũi tên trái và phải để xem từng giá trị.`}
            tabIndex={0}
            {...hoverHandlers}
          >
          <defs>
            <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity="0.22" />
              <stop offset="100%" stopColor={color} stopOpacity="0.01" />
            </linearGradient>
          </defs>

          {gaps.map((gap, index) => <rect key={index} x={gap.x} y={PAD.top} width={gap.width}
            height={HEIGHT - PAD.top - PAD.bottom} fill="#edf2f7" />)}
          {ticks.map((t, idx) => (
            <g key={idx}>
              <line
                x1={PAD.left}
                x2={WIDTH - PAD.right}
                y1={t.y}
                y2={t.y}
                stroke="#e2e8f0"
                strokeDasharray="3 3"
              />
              <text x={PAD.left - 8} y={t.y + 3.5} textAnchor="end" fontSize="10.5" fontWeight="600" fill="#64748b">
                {t.label}
              </text>
            </g>
          ))}

          {xLabels.map((t, idx) => (
            <text
              key={idx}
              x={t.x}
              y={HEIGHT - 7}
              textAnchor={idx === 0 && xLabels.length > 1 ? 'start' : idx === xLabels.length - 1 && xLabels.length > 1 ? 'end' : 'middle'}
              fontSize="10.5"
              fontWeight="600"
              fill="#64748b"
            >
              {t.label}
            </text>
          ))}

          {areaPath && <path d={areaPath} fill={`url(#${gradId})`} />}
          {linePath && (
            <path
              d={linePath}
              fill="none"
              stroke={color}
              strokeWidth="2.4"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          )}

          {points.length <= 45 &&
            points.map((pt, idx) => (
              <circle
                key={idx}
                cx={pt.x}
                cy={pt.y}
                r={points.length === 1 ? 5 : 3.2}
                fill="#ffffff"
                stroke={color}
                strokeWidth="2"
              >
                <title>{`${tickFormatter(pt.label)}: ${isSpeed ? pt.v.toLocaleString('en-GB', { maximumFractionDigits: 2 }) : formatTrafficFlow(pt.v)}`}</title>
              </circle>
            ))}
            {activePoint && (
              <g pointerEvents="none">
              <line
                x1={activePoint.x} x2={activePoint.x}
                y1={PAD.top} y2={HEIGHT - PAD.bottom}
                stroke={color} strokeWidth="1.5" strokeDasharray="4 3"
              />
              <circle cx={activePoint.x} cy={activePoint.y} r="5" fill="#fff" stroke={color} strokeWidth="2.5" />
              </g>
            )}
          </svg>
          {activePoint && (
            <div className="sci-chart__tooltip" style={tooltipPosition} aria-hidden="true">
              <time>{tooltipFormatter(activePoint.label)}</time>
              <strong style={{ color }}>
                {isSpeed ? activePoint.v.toLocaleString('vi-VN', { maximumFractionDigits: 2 }) : formatTrafficFlow(activePoint.v)}
              </strong>
              {unit && <span>{unit}</span>}
            </div>
          )}
        </div>
      )}

      {hasData && (
        <div className="sci-chart__range">
          <span>Min: <strong>{isSpeed ? min.toFixed(1) : formatTrafficFlow(min)}</strong></span>
          <span>Trung bình: <strong>{isSpeed ? avg.toFixed(1) : formatTrafficFlow(avg)}</strong></span>
          <span>Max: <strong>{isSpeed ? max.toFixed(1) : formatTrafficFlow(max)}</strong></span>
        </div>
      )}
    </div>
  )
}

function formatTooltipTime(label) {
  if (!label) return ''
  return formatRecordingDateTime(label)
}

function formatTick(label) {
  if (!label) return ''
  return formatRecordingTime(label)
}
