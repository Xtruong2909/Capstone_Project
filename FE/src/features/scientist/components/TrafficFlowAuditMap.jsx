const WIDTH = 1000
const HEIGHT = 500
const PAD = 40

function positionAt(points, seconds) {
  let left = 0
  let right = points.length
  while (left < right) {
    const middle = (left + right) >> 1
    if (points[middle].seconds <= seconds) left = middle + 1
    else right = middle
  }
  const before = points[left - 1]
  if (!before) return null
  if (Math.abs(before.seconds-seconds) < .001) return before
  const after = points[left]
  if (!after || after.seconds-before.seconds > 2 || after.segment !== before.segment) return null
  const fraction = (seconds-before.seconds)/(after.seconds-before.seconds)
  return { lat: before.lat+(after.lat-before.lat)*fraction, lng: before.lng+(after.lng-before.lng)*fraction }
}

export default function TrafficFlowAuditMap({ audit, seconds, trackId, onTrack, coordinates = 'geographic',
  caption = 'Quỹ đạo gốc gần đường đếm · Không lấy mẫu · BẮC ↑' }) {
  const { a, b } = audit.bounds
  const cosLat = coordinates === 'geographic' ? Math.max(.001, Math.cos((a.lat + b.lat) / 2 * Math.PI / 180)) : 1
  const scale = Math.min((WIDTH-2*PAD)/(((b.lng-a.lng)*cosLat) || 1), (HEIGHT-2*PAD)/((b.lat-a.lat) || 1))
  const originX = (WIDTH-(b.lng-a.lng)*cosLat*scale)/2
  const originY = (HEIGHT-(b.lat-a.lat)*scale)/2
  // Named geographic fields: X uses longitude; Y increases toward south.
  const project = (point) => ({ x: originX+(point.lng-a.lng)*cosLat*scale, y: originY+(b.lat-point.lat)*scale })
  const start = project(audit.line.a)
  const end = project(audit.line.b)
  return <svg className="flow-preview-map flow-audit-map" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label="Phát lại tất cả quỹ đạo gần đường đếm trong phút kiểm chứng">
    <rect width={WIDTH} height={HEIGHT} fill="#0d2236" rx="16" />
    {audit.trajectories.map((track) => {
      const selected = track.track_id === trackId
      const position = positionAt(track.points, seconds)
      const marker = position && project(position)
      // Never draw a continuous stroke across a time gap over the accepted guard.
      const path = track.points.map((point, index) => {
        const p = project(point)
        const previous = track.points[index - 1]
        return `${!previous || point.seconds - previous.seconds > 2 || point.segment !== previous.segment ? 'M' : 'L'}${p.x},${p.y}`
      }).join(' ')
      return <g key={track.track_id}>
        <path d={path} fill="none" stroke={selected ? '#ffbd59' : '#60a7cb'} opacity={selected ? .95 : .14} strokeWidth={selected ? 3 : 1.5} />
        {marker && <g onClick={() => onTrack(track.track_id)} className="flow-audit-vehicle">
          <circle cx={marker.x} cy={marker.y} r={selected ? 8 : 5} fill={selected ? '#ffbd59' : '#64e6be'} stroke="#0d2236" strokeWidth="2" />
          <text x={marker.x+10} y={marker.y-10} fill={selected ? '#ffe0a8' : '#b7eddf'} fontSize="16">#{track.track_id}</text>
        </g>}
      </g>
    })}
    <line x1={start.x} y1={start.y} x2={end.x} y2={end.y} stroke="#ffdf7a" strokeWidth="4" strokeDasharray="9 4" />
    {[['A', start], ['B', end]].map(([label, point]) => <g key={label}><circle cx={point.x} cy={point.y} r="7" fill="#ffdf7a" /><text x={point.x+10} y={point.y-10} fill="#ffdf7a" fontSize="20">{label}</text></g>)}
    <text x="24" y="30" fill="#c4ddeb" fontSize="16">{caption}</text>
    <text x="24" y={HEIGHT-20} fill="#c4ddeb" fontSize="15">{audit.trajectories.length} xe ứng viên · Không nối chuyển động qua khoảng trống &gt; 2 giây</text>
  </svg>
}
