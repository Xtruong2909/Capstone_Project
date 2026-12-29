import { useId } from 'react'

const WIDTH = 1000
const HEIGHT = 600
const PAD = 42

export default function TrafficCountingMap({ source, line, anchor, isDrawing, onPoint,
  coordinates = 'geographic', region, events = [], captions }) {
  const gridId = useId()
  const { a, b } = source.bounds
  const cosLat = coordinates === 'geographic' ? Math.max(.001, Math.cos((a.lat + b.lat) / 2 * Math.PI / 180)) : 1
  const scale = Math.min((WIDTH - 2 * PAD) / ((b.lng - a.lng) * cosLat || 1),
    (HEIGHT - 2 * PAD) / (b.lat - a.lat || 1))
  const usedWidth = (b.lng - a.lng) * cosLat * scale
  const usedHeight = (b.lat - a.lat) * scale
  // All points use named lat/lng fields. X is longitude; north points upward.
  const project = ({ lat, lng }) => ({
    x: (WIDTH - usedWidth) / 2 + (lng - a.lng) * cosLat * scale,
    y: (HEIGHT - usedHeight) / 2 + (b.lat - lat) * scale,
  })
  const pointAt = (x, y) => ({
    lat: b.lat - (y - (HEIGHT - usedHeight) / 2) / scale,
    lng: a.lng + (x - (WIDTH - usedWidth) / 2) / (cosLat * scale),
  })
  const select = (event) => {
    if (!isDrawing) return
    const svg = event.currentTarget
    const matrix = svg.getScreenCTM()
    if (!matrix) return
    const position = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse())
    onPoint(pointAt(position.x, position.y))
  }
  const start = line ? project(line.a) : null
  const end = line ? project(line.b) : null
  const selected = anchor ? project(anchor) : null
  const regionStart = region && project({ lng: region[0], lat: region[3] })
  const regionEnd = region && project({ lng: region[2], lat: region[1] })
  return <svg className={`flow-preview-map ${isDrawing ? 'is-drawing' : ''}`} viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
    role="img" aria-label={`Sơ đồ quỹ đạo ${source.batch_name} và đường đếm A B`} onClick={select}>
    <defs><pattern id={gridId} width="50" height="50" patternUnits="userSpaceOnUse"><path d="M 50 0 L 0 0 0 50" fill="none" stroke="#203b55" strokeWidth="1" /></pattern></defs>
    <rect width={WIDTH} height={HEIGHT} fill="#0d2236" rx="20" />
    <rect width={WIDTH} height={HEIGHT} fill={`url(#${gridId})`} rx="20" />
    {regionStart && <rect x={regionStart.x} y={regionStart.y} width={regionEnd.x - regionStart.x}
      height={regionEnd.y - regionStart.y} fill="#61d6c0" fillOpacity=".12" stroke="#61d6c0" strokeDasharray="7 5" />}
    {source.trajectories.map((track) => <path key={track.track_id}
      d={track.points.map((point, index) => {
        const p = project(point)
        return `${!index || point.breakBefore ? 'M' : 'L'}${p.x},${p.y}`
      }).join(' ')}
      fill="none" stroke="#68baf2" strokeWidth="2" opacity="0.4" />)}
    {events.map((event, index) => {
      const p = project({ lng: event.x, lat: event.y })
      return <circle key={index} cx={p.x} cy={p.y} r="5" fill={event.direction === 'positive' ? '#62e3b4' : '#ffadbc'}>
        <title>{event.track} · {event.direction === 'positive' ? '− → +' : '+ → −'}</title>
      </circle>
    })}
    {start && end && <g>
      <line x1={start.x} y1={start.y} x2={end.x} y2={end.y} stroke="#ffc857" strokeWidth="6" />
      {[['A', start], ['B', end]].map(([label, point]) => <g key={label}>
        <circle cx={point.x} cy={point.y} r="11" fill="#ffc857" stroke="#0d2236" strokeWidth="3" />
        <text x={point.x + 15} y={point.y - 15} fill="#ffe4a7" fontSize="24" fontWeight="700">{label}</text>
      </g>)}
    </g>}
    {selected && <circle cx={selected.x} cy={selected.y} r="12" fill="#70e0bc" />}
    <text x="28" y="40" fill="#b7d2e8" fontSize="18">{captions?.top || 'BẮC ↑ · Tọa độ thực · Không phải bản đồ nền'}</text>
    <text x="28" y={HEIGHT - 24} fill="#b7d2e8" fontSize="17">{captions?.bottom ||
      `Hiển thị ${source.trajectories.length} quỹ đạo mẫu · Phép đếm dùng toàn bộ session`}</text>
  </svg>
}
