import { useEffect, useMemo, useRef, useState } from 'react'
import { Activity, ChevronLeft, ChevronRight, MousePointer2, Scissors } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { getCompletedFeatureRequest, useFeatureMetadata, useFeatureRows, useFeatureRun, useFeatureTrajectory, useFeatureViewState } from '../../../hooks/useFeatureEda'
import { useTrafficTemporalAggregation } from '../../../hooks/useTrafficTemporalAggregation'
import { featureEdaService } from '../../../services/featureEdaService'
import TrafficCountingMap from '../components/TrafficCountingMap'
import FlowLineChart from '../components/LineChart'
import TrafficSpeedChart from '../components/TrafficSpeedChart'
import TrafficFlowAuditMap from '../components/TrafficFlowAuditMap'
import './TrafficFlowPreviewPage.css'
import EdaMethods from '../components/EdaMethods'

const fields = [
  ['timestamp', 'Timestamp', 'Thời điểm'], ['track', 'Track ID', 'Mã quỹ đạo'],
  ['x', 'X / Longitude', 'X / Kinh độ'], ['y', 'Y / Latitude', 'Y / Vĩ độ'],
  ['category', 'Vehicle category', 'Loại phương tiện'],
  ['speed', 'Speed / X component', 'Vận tốc / thành phần X'], ['speed_y', 'Speed Y', 'Vận tốc Y'],
  ['acceleration', 'Acceleration / X component', 'Gia tốc / thành phần X'],
  ['acceleration_y', 'Acceleration Y', 'Gia tốc Y'],
  ['lateral_acceleration', 'Lateral acceleration', 'Gia tốc ngang'],
]
const metrics = [
  ['traffic_flow', 'Traffic flow', 'Lưu lượng', 'xe/phút', 'Confirmed crossings / 1 minute', 'Lượt cắt đã xác nhận / 1 phút', 'Need an observed minute and a verified counting line, or valid existing flow.', 'Cần phút có đủ quan sát và đường A–B đã xác nhận, hoặc lưu lượng có sẵn hợp lệ.'],
  ['flow_positive', 'Positive flow', 'Lưu lượng hướng dương', 'xe/phút', 'Negative to positive crossings / 1 minute', 'Lượt cắt từ phía âm sang phía dương / 1 phút', 'Requires directional crossing observations.', 'Cần dữ liệu lượt cắt có phân hướng.'],
  ['flow_negative', 'Negative flow', 'Lưu lượng hướng âm', 'xe/phút', 'Positive to negative crossings / 1 minute', 'Lượt cắt từ phía dương sang phía âm / 1 phút', 'Requires directional crossing observations.', 'Cần dữ liệu lượt cắt có phân hướng.'],
  ['vehicle_count', 'Vehicles in view', 'Xe trong vùng', 'xe', 'Distinct track IDs in the minute', 'Số Track ID phân biệt trong phút', 'Requires track IDs and valid coordinates or a stored count.', 'Cần Track ID và tọa độ hợp lệ hoặc số đếm đã lưu.'],
  ['avg_speed', 'Mean speed', 'Vận tốc trung bình', 'm/s', 'Mean of the individual vehicle means', 'Trung bình các giá trị trung bình theo xe', 'Requires mapped speed and known units.', 'Cần ánh xạ vận tốc và đơn vị đã xác nhận.'],
  ['traffic_density', 'Traffic density', 'Mật độ giao thông', 'xe/km', 'Mean simultaneous vehicles per frame / road length in km', 'Số xe đồng thời trung bình mỗi khung hình / chiều dài đoạn đường (km)', 'Requires an observed road region, measured length, and a complete minute.', 'Cần vùng đoạn đường đã xác nhận, chiều dài đo thực tế và phút có đủ quan sát.'],
  ['avg_acceleration', 'Mean longitudinal acceleration', 'Gia tốc dọc trung bình', 'm/s²', 'Mean signed acceleration per vehicle', 'Trung bình gia tốc dọc có dấu theo xe', 'Requires longitudinal acceleration or paired velocity and acceleration vectors.', 'Cần gia tốc dọc hoặc cặp vector vận tốc và gia tốc.'],
  ['speed_std', 'Speed standard deviation', 'Độ lệch chuẩn vận tốc', 'm/s', 'Population standard deviation across vehicle mean speeds', 'Độ lệch chuẩn tổng thể giữa vận tốc trung bình của các xe', 'Requires valid speed.', 'Cần vận tốc hợp lệ.'],
  ['avg_lateral_acceleration_magnitude', 'Mean lateral acceleration magnitude', 'Độ lớn gia tốc ngang trung bình', 'm/s²', 'Average per-vehicle means of |lateral acceleration|', 'Lấy trị tuyệt đối gia tốc ngang ở từng điểm, trung bình theo xe rồi trung bình giữa các xe', 'Requires signed lateral acceleration or paired velocity and acceleration vectors.', 'Cần gia tốc ngang hoặc đủ thành phần vectơ để suy ra gia tốc vuông góc với hướng chuyển động.'],
]
const kinematicsColumns = [
  ['speed_std', 'Std_speed', 'm/s'],
  ['avg_acceleration', 'Mean_lon_acc', 'm/s²'],
  ['avg_lateral_acceleration_magnitude', 'Mean_abs_lat_acc', 'm/s²'],
]
const standardCharts = ['vehicle_count', 'traffic_flow', ...kinematicsColumns.map(([key]) => key)]
const pageSize = 60
const blank = () => ['', '', '', '']

const YINGTIAN_TIME_ZONE = 'Asia/Shanghai'
const INGOLSTADT_TIME_ZONE = 'Europe/Berlin'

export function featureRecordingStart(profile, recording) {
  if (profile === 'swiftraj_yingtian') return recording?.scheduled_start
  if (profile !== 'continuous_timelines') return undefined
  const match = /^Intersection_[123]_pool-d([123])_([01]\d|2[0-3])_([0-5]\d)_([0-5]\d)_\d{1,2}_\d{1,2}\.csv$/i.exec(recording?.filename ?? '')
  if (!match) return undefined
  const [, day, hour, minute, second] = match
  // TUMDOT-ING's three survey days were July 4–6, 2023, in CEST.
  return '2023-07-0' + (Number(day) + 3) + 'T' + [hour, minute, second].join(':') + '+02:00'
}

function featureTimeZone(profile) {
  if (profile === 'continuous_timelines') return INGOLSTADT_TIME_ZONE
  if (profile === 'swiftraj_yingtian') return YINGTIAN_TIME_ZONE
  if (profile === 'songdo') return 'Asia/Seoul'
  return profile === 'pneuma' ? 'Europe/Athens' : 'UTC'
}

export function featureInstant(value, recordingStart) {
  if (!value) return null
  const elapsed = /^(-?\d+(?:\.\d+)?) s$/.exec(value)
  const milliseconds = elapsed && recordingStart
    ? Date.parse(recordingStart) + Number(elapsed[1]) * 1000
    : value.includes('T') ? Date.parse(value) : NaN
  return Number.isFinite(milliseconds) ? new Date(milliseconds) : null
}

function YingtianRecordingHours({ recording, text }) {
  const start = featureInstant(recording?.scheduled_start)
  const end = featureInstant(recording?.scheduled_end)
  if (!start || !end) return null
  const format = new Intl.DateTimeFormat(text('en-GB', 'vi-VN'), {
    timeZone: YINGTIAN_TIME_ZONE, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  })
  return <p className="flow-preview-map-help">{text('Recording time (Nanjing)', 'Khung giờ ghi hình (Nam Kinh)')}:
    {' '}{format.format(start)} – {format.format(end)}</p>
}

function TrajectoryMap({ trajectory, line, anchor, events, road, coordinates, drawing, onPoint, text }) {
  const tracks = trajectory?.tracks || []
  const points = tracks.flatMap((track) => track.points)
  if (!points.length) return <p role="status">{text('No valid trajectory points.', 'Không có điểm quỹ đạo hợp lệ.')}</p>
  const namedPoint = ([x, y]) => ({ lng: x, lat: y })
  const geometry = [...points, ...events, ...(line ? [line.a, line.b].map(([x, y]) => ({ x, y })) : []),
    ...(road ? [{ x: road[0], y: road[1] }, { x: road[2], y: road[3] }] : [])]
  const source = {
    bounds: {
      a: { lng: Math.min(...geometry.map((p) => p.x)), lat: Math.min(...geometry.map((p) => p.y)) },
      b: { lng: Math.max(...geometry.map((p) => p.x)), lat: Math.max(...geometry.map((p) => p.y)) },
    },
    trajectories: tracks.map((track) => ({
      track_id: track.id,
      points: track.points.map((point, index) => ({
        lng: point.x, lat: point.y,
        breakBefore: index > 0 && track.points[index - 1].segment !== point.segment,
      })),
    })),
  }
  return <TrafficCountingMap source={source} coordinates={coordinates} region={road} events={events}
    line={line ? { a: namedPoint(line.a), b: namedPoint(line.b) } : null}
    anchor={anchor ? namedPoint(anchor) : null} isDrawing={drawing} onPoint={({ lng, lat }) => onPoint([lng, lat])}
    captions={{
      top: coordinates === 'geographic'
        ? text('NORTH ↑ · Real coordinates · No basemap', 'BẮC ↑ · Tọa độ thực · Không phải bản đồ nền')
        : text('X / Y (m) · Source coordinates', 'X / Y (m) · Tọa độ gốc'),
      bottom: text(`${tracks.length} sampled tracks · Counting uses all valid points`,
        `${tracks.length} quỹ đạo mẫu · Phép đếm dùng toàn bộ điểm hợp lệ`),
    }} />
}

function Table({ rows, headers, units }) {
  return <div className="flow-preview-table-scroll"><table>
    <thead><tr>{headers.map((header, index) => <th key={header} scope="col">{header}
      {units?.[index] && <small className="sci-feature-column-unit">{units[index]}</small>}
    </th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>{row.map((value, i) => <td key={i}>{value ?? '—'}</td>)}</tr>)}</tbody>
  </table></div>
}

function CountingStats({ summary, text, number, preview = false }) {
  const speed = summary.crossing_speed_samples ? summary.crossing_speed_sum * 3.6 / summary.crossing_speed_samples : null
  return <div className="flow-preview-stats flow-preview-stats--four">
    <article><span>{text('Crossings · both directions', 'Lượt qua đường · cả hai chiều')}</span><strong>{number(summary.positive + summary.negative)}</strong><small>{summary.filename}</small></article>
    {preview ? <article><span>{text('Mean speed across A–B · both directions', 'Vận tốc TB qua A–B · cả hai chiều')}</span>
      <strong className="flow-preview-speed-value">{speed == null ? '—' : number(speed) + ' km/h'}</strong>
      <small>{number(summary.crossing_speed_samples ?? 0)} {text('crossings with valid speed', 'lượt có vận tốc hợp lệ')}</small>
    </article> : <article><span>{text('Positive direction', 'Hướng dương')} − → +</span><strong>{number(summary.positive)}</strong></article>}
    <article><span>{text('Minutes with confirmed flow', 'Phút có lưu lượng xác nhận')}</span><strong>{number(summary.valid.traffic_flow)} / {number(summary.minutes)}</strong></article>
    {preview ? <article><span>{text('Rejected side changes', 'Đoạn đổi phía bị loại')}</span>
      <strong>{number(summary.rejected_crossing_segments ?? 0)}</strong>
      <small>{text('Time gap or implausible displacement', 'Gián đoạn hoặc dịch chuyển không hợp lý')}</small>
    </article> : <article><span>{text('Negative direction', 'Hướng âm')} + → −</span><strong>{number(summary.negative)}</strong></article>}
  </div>
}

function MinuteFeatureTable({ rows, timeLabel, text, number }) {
  const eligibleRows = rows.filter((row) => Number.isFinite(row.traffic_flow))
  const optionalValue = (value) => value == null ? null : number(value)
  return <section className="flow-preview-table-card sci-feature-minute-table">
    <div className="flow-preview-section-title">
      <h4>{text('Traffic features by minute', 'Đặc trưng giao thông theo phút')}</h4>
    </div>
    {eligibleRows.length > 0 ? <Table headers={[text('Time', 'Thời gian'), text('Vehicles in view', 'Xe trong vùng'),
      text('Traffic flow', 'Lưu lượng')]}
      units={[null, text('vehicles', 'xe'), text('veh/min', 'xe/phút')]}
      rows={eligibleRows.map((row) => [timeLabel(row.timestamp), optionalValue(row.vehicle_count),
        optionalValue(row.traffic_flow)])} /> : <p>{text('No eligible flow minutes on this page.', 'Trang này không có phút đủ điều kiện tính lưu lượng.')}</p>}
  </section>
}

function Series({ api, job, session, previousSession, nextSession, profile, recordings, preview = false, trajectory, summary, text, number }) {
  const [page, setPage] = useFeatureViewState(api, `series:${job.id}:${preview}`, { session, offset: 0 })
  const offset = page.session === session ? page.offset : 0
  if (page.session !== session) setPage({ session, offset: 0 })
  const state = useFeatureRows(api, job.id, offset, pageSize, session, previousSession, nextSession,
    'rows', 0, preview ? undefined : job.result.sessions)
  if (state.error) return <p role="alert">{text('Could not load series.', 'Không tải được chuỗi thời gian.')}</p>
  const visible = state.data ? state : !preview && state.previous
  if (!visible) return <p role="status">{text('Loading series…', 'Đang tải chuỗi thời gian…')}</p>
  const { rows, total } = visible.data
  const yingtian = profile === 'swiftraj_yingtian'
  const ingolstadt = profile === 'continuous_timelines'
  const recording = recordings.find((item) => item.session_id === (visible.sessionId ?? session))
  const recordingStart = featureRecordingStart(profile, recording)
  const timeZone = featureTimeZone(profile)
  const timeLabel = (value, verbose = false) => {
    const instant = featureInstant(value, recordingStart)
    if (!instant) return value
    return new Intl.DateTimeFormat('vi-VN', {
      timeZone, hour: '2-digit', minute: '2-digit',
      ...(verbose ? { day: '2-digit', month: '2-digit' } : {}),
    }).format(instant)
  }
  return <div className="flow-preview sci-feature-series" aria-busy={state.loading || undefined}>
    {yingtian && !preview && <YingtianRecordingHours recording={recording} text={text} />}
    {ingolstadt && recordingStart && !preview && <p className="flow-preview-map-help">
      {text('Ingolstadt local time (CEST)', 'Giờ địa phương Ingolstadt (CEST)')}
    </p>}
    {state.loading && <span className="sci-feature-series-loading" role="status">
      {text('Loading selected data…', 'Đang tải dữ liệu đã chọn…')}
    </span>}
    {preview ? <PreviewSeries api={api} job={job} session={session} profile={profile} trajectory={trajectory}
      summary={summary} text={text} number={number} rows={rows} timeLabel={timeLabel} recordingStart={recordingStart} />
      : rows.length > 0 ? <MinuteFeatureTable key={`${visible.sessionId}:${visible.offset}`} rows={rows} timeLabel={timeLabel} text={text} number={number} />
        : <p>{text('No rows.', 'Không có dữ liệu.')}</p>}
    {total > pageSize && <div className="sci-eda__pagination">
      <button type="button" className="btn-secondary" disabled={state.loading || !offset}
        onClick={() => setPage({ session, offset: offset - pageSize })}>{text('Previous', 'Trước')}</button>
      <span>{preview ? `${number(visible.offset + 1)}–${number(visible.offset + rows.length)} / ${number(total)}`
        : `${text('Page', 'Trang')} ${number(visible.offset / pageSize + 1)} / ${number(Math.ceil(total / pageSize))}`}</span>
      <button type="button" className="btn-secondary" disabled={state.loading || offset+pageSize >= total}
        onClick={() => setPage({ session, offset: offset + pageSize })}>{text('Next', 'Sau')}</button>
    </div>}
  </div>
}

function PreviewSeries({ api, job, session, profile, trajectory, summary, text, number, rows, timeLabel, recordingStart }) {
  const [showTimeGaps, setShowTimeGaps] = useState(false)
  const status = {
    complete: text('Complete', 'Đủ quan sát'), incomplete: text('Incomplete', 'Không đủ mẫu thời gian'),
    missing: text('No observations', 'Không có quan sát'), outside_coverage: text('Outside observed extent', 'Ngoài vùng quan sát'),
    unverified: text('Unverified', 'Chưa xác nhận'),
  }
  const observed = ['observed_crossings', 'Observed crossings', 'Lượt cắt quan sát được', 'lượt', '', '', '', '']
  const vehicles = metrics.find(([key]) => key === 'vehicle_count')
  const flow = metrics[0]
  const displayedMetrics = [vehicles, flow, ...standardCharts.slice(2).map((key) => metrics.find(([name]) => key === name))]
  const minutes = rows.map((row) => row.minute)
  const lastRow = rows.at(-1)
  const endMinute = lastRow ? lastRow.minute + (lastRow.minute_count ?? 1) - 1 : undefined
  const minuteLabel = (minute) => rows[0]?.absolute
    ? timeLabel(new Date(minute * 60_000).toISOString())
    : timeLabel(`${minute * 60} s`)
  const chartRows = (key) => showTimeGaps ? rows : rows.filter((row) => Number.isFinite(row[key]))
  const chartSeries = (key) => {
    const visible = chartRows(key)
    return {
      labels: visible.map((row) => row.timestamp),
      values: visible.map((row) => row[key]),
      ...(showTimeGaps ? { minutes, endMinute, minuteLabel } : {}),
    }
  }
  const speedRows = chartRows('crossing_speed_kmh').map((row) => ({
    timestamp: row.timestamp, minute: row.minute, endMinute: row.minute + (row.minute_count ?? 1) - 1,
    displayedSpeed: row.crossing_speed_kmh, displayedSpeedSamples: row.crossing_speed_samples,
  }))
  const optionalValue = (value, unit = '') => value == null ? null : number(value) + unit
  const flowMinute = rows.find((row) => Number.isFinite(row.traffic_flow))
  const countMinute = rows.find((row) => Number.isFinite(row.vehicle_count))
  const densityMinute = rows.find((row) => Number.isFinite(row.traffic_density))
  const speedMinute = rows.find((row) => Number.isFinite(row.avg_speed))
  const accelerationMinute = rows.find((row) => Number.isFinite(row.avg_acceleration))
  const lateralMinute = rows.find((row) => Number.isFinite(row.avg_lateral_acceleration_magnitude))
  const roadLength = job.result.config.road_length_m
  const suppliedFlow = job.result.config.aggregation_id || job.result.config.columns?.flow
  return <div className="flow-preview sci-feature-series">
    {rows.length > 0 && <section className="flow-preview-table-card">
      <h4>{text('Speed and acceleration by minute', 'Vận tốc và gia tốc theo phút')}</h4>
      <Table headers={[text('Time', 'Thời điểm'), ...kinematicsColumns.map(([, label, unit]) => `${label} (${unit})`)]}
        rows={rows.map((row) => [timeLabel(row.timestamp, true),
          ...kinematicsColumns.map(([key]) => optionalValue(row[key]))])} />
    </section>}
    <EdaMethods step={6} text={text} items={[
      [text('Traffic flow through A–B', 'Lưu lượng qua A–B'), 'q = C / Δt',
        text('C counts crossings in the selected direction(s); Δt is one observed minute. A missing minute is not zero.',
          'C là số lượt cắt theo hướng đã chọn; Δt là một phút đủ quan sát. Phút thiếu không được tính là 0.'),
        flowMinute ? `${timeLabel(flowMinute.timestamp, true)} · q = ${suppliedFlow
          ? `${number(flowMinute.traffic_flow)} ${text('vehicles/min (from source)', 'xe/phút (từ dữ liệu nguồn)')}`
          : `${number(flowMinute.traffic_flow)} / 1 = ${number(flowMinute.traffic_flow)} ${text('vehicles/min', 'xe/phút')}`}` : null],
      [text('Vehicles observed in the area', 'Xe xuất hiện trong vùng'), 'N = |{track_id}|',
        text('The vertical bars mean the number of distinct IDs in the minute, not the number of trajectory points.',
          'Hai dấu | | chỉ số mã xe khác nhau trong phút, không phải số điểm quỹ đạo.'),
        countMinute ? `${timeLabel(countMinute.timestamp, true)} · N = ${number(countMinute.vehicle_count)} ${text('vehicles', 'xe')}` : null],
      [text('Average crossing speed', 'Vận tốc trung bình qua A–B'), 'v̄ = (Σ vᵢ / n) × 3.6',
        text('vᵢ is a valid crossing speed in m/s; n is the count of crossings with speed. The factor 3.6 converts m/s to km/h.',
          'vᵢ là vận tốc hợp lệ tại lượt cắt (m/s); n là số lượt có vận tốc. Nhân 3,6 để đổi sang km/h.'),
        summary.crossing_speed_samples && Number.isFinite(summary.crossing_speed_sum)
          ? `v̄ = (${number(summary.crossing_speed_sum)} / ${number(summary.crossing_speed_samples)}) × 3.6 ≈ ${number(summary.crossing_speed_sum * 3.6 / summary.crossing_speed_samples)} km/h` : null],
      [text('Traffic density', 'Mật độ giao thông'), 'D = N̄ / L',
        text('N̄ is the time-weighted mean number of vehicles simultaneously in the region; L is the road length in km.',
          'N̄ là số xe đồng thời trung bình theo thời gian trong vùng; L là chiều dài đoạn đường tính bằng km.'),
        densityMinute && Number.isFinite(roadLength) ? `${timeLabel(densityMinute.timestamp, true)} · L = ${number(roadLength / 1000)} km · D = ${number(densityMinute.traffic_density)} ${text('vehicles/km', 'xe/km')}` : null],
      [text('Speed and acceleration in the area', 'Vận tốc và gia tốc trong vùng'),
          'v̄ = Σ v̄ᵢ / nᵥ\nσᵥ = √[Σ (v̄ᵢ − v̄)² / nᵥ]\nā = Σ āᵢ / nₐ\nA⊥ = Σ meanᵢ(|a⊥|) / n⊥',
          text('Each vehicle contributes one mean per minute; n counts vehicles with a valid value for that metric. Longitudinal acceleration keeps its sign; lateral acceleration uses its absolute value before averaging.',
            'Mỗi xe đóng góp một giá trị trung bình trong phút; n đếm số xe có giá trị hợp lệ cho từng chỉ số. Gia tốc dọc giữ dấu; a⊥ là gia tốc ngang, lấy trị tuyệt đối trước khi tính trung bình.'),
          [
            speedMinute && `${timeLabel(speedMinute.timestamp, true)} · v̄ = ${number(speedMinute.avg_speed)} m/s${Number.isFinite(speedMinute.speed_std) ? ` · σᵥ = ${number(speedMinute.speed_std)} m/s` : ''}`,
            accelerationMinute && `${timeLabel(accelerationMinute.timestamp, true)} · ā = ${number(accelerationMinute.avg_acceleration)} m/s²`,
            lateralMinute && `${timeLabel(lateralMinute.timestamp, true)} · A⊥ = ${number(lateralMinute.avg_lateral_acceleration_magnitude)} m/s²`,
          ].filter(Boolean).join('\n') || null],
    ]} />
    <label className="flow-preview-coverage-confirmation sci-feature-chart-legend">
      <input type="checkbox" checked={showTimeGaps} onChange={(event) => setShowTimeGaps(event.target.checked)} />
      <span>{text('Show gaps on the time axis', 'Hiện khoảng trống theo thời gian thực')}</span>
    </label>
    <p className="flow-preview-map-help sci-feature-chart-legend">
      {showTimeGaps
        ? text('Gray bands: no valid value for this metric.', 'Vùng xám: chỉ số không có giá trị hợp lệ.')
        : text('Only minutes with a value are plotted, at equal spacing. No values are filled in.',
          'Chỉ nối các phút có số liệu, cách đều nhau. Không điền giá trị cho phút thiếu.')}
    </p>
    <div className="flow-preview-chart-grid sci-feature-chart-grid">
    {displayedMetrics.map(([key, en, vi, metricUnit, , , reasonEn, reasonVi]) => <article key={key}>
      <h4>{key === 'vehicle_count' ? text('Vehicles in view', 'Xe xuất hiện trong vùng')
        : key === 'traffic_flow' ? text('Vehicles crossing the line', 'Xe vượt đường đếm') : text(en, vi)}</h4>
      {key === 'vehicle_count' || key === 'traffic_flow' ? <>
        <p>{key === 'vehicle_count' ? 'Một xe có thể xuất hiện ở nhiều phút liên tiếp.'
          : 'Chỉ tính lượt giao cắt. Phút thiếu quan sát không quy thành 0 xe/phút.'}</p>
        <FlowLineChart {...chartSeries(key)}
          title={key === 'traffic_flow' ? 'Traffic Flow qua đường đếm' : 'Số lượng phương tiện'}
          unit={metricUnit} color={key === 'vehicle_count' ? '#60a5fa' : '#245fe0'}
          tickFormatter={(value) => timeLabel(value)} tooltipFormatter={(value) => timeLabel(value, true)} />
        {key === 'traffic_flow' && rows.some((row) => row.traffic_flow == null && row.observed_crossings != null) &&
          <details><summary>Lượt cắt quan sát được (chưa xác nhận lưu lượng)</summary>
            <FlowLineChart {...chartSeries('observed_crossings')}
              title={text(observed[1], observed[2])} unit={observed[3]} tickFormatter={(value) => timeLabel(value)}
              tooltipFormatter={(value) => timeLabel(value, true)} /></details>}
      </> : rows.some((row) => row[key] != null) ? <div className="sci-uv__chart">
      <ResponsiveContainer width="100%" height="100%"><LineChart data={chartRows(key)} margin={{ top: 12, left: 18, right: 20 }}>
        <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="timestamp" tickFormatter={(value) => timeLabel(value)} minTickGap={35} />
        <YAxis width={55} tickFormatter={number} /><Tooltip labelFormatter={(value) => timeLabel(value, true)}
          formatter={(value) => [number(value) + ' ' + metricUnit, text(en, vi)]} />
        <Line dataKey={key} stroke="#2563eb" strokeWidth={2} connectNulls={false} isAnimationActive={false} />
      </LineChart></ResponsiveContainer>
      </div> : <p>{text('Not available on this page.', 'Không khả dụng ở trang này.')} {text(reasonEn, reasonVi)}</p>}
    </article>)}
    </div>
    <TrafficSpeedChart rows={speedRows} minuteLabel={showTimeGaps ? minuteLabel : undefined} timeFormatter={(value) => timeLabel(value)}
      dateTimeFormatter={(value) => timeLabel(value, true)}
      summary={{
        speedSamples: summary.crossing_speed_samples ?? 0,
        meanSpeed: summary.crossing_speed_samples ? summary.crossing_speed_sum * 3.6 / summary.crossing_speed_samples : null,
      }} />
    {rows.length ? <section className="flow-preview-table-card">
      <div className="flow-preview-section-title">
        <h4>{text('Two measures, two counts', 'Hai đại lượng, hai cách đếm')}</h4>
        <small>{recordingStart ? (profile === 'continuous_timelines'
          ? text('Ingolstadt local time (CEST)', 'Giờ địa phương Ingolstadt (CEST)')
          : text('Nanjing time (UTC+8)', 'Giờ Nam Kinh (UTC+8)'))
          : rows[0]?.absolute ? (profile === 'songdo' ? 'Giờ Hàn Quốc' : profile === 'pneuma' ? 'Giờ Athens' : 'UTC')
            : 'Thời gian tương đối'}</small>
      </div>
      <Table headers={['Thời điểm', 'Xe trong vùng', 'Chiều 1 (−→+)', 'Chiều 2 (+→−)', 'Lưu lượng',
        'Vận tốc TB qua A–B', 'Lượt có vận tốc', 'Mốc thời gian']}
        rows={rows.map((row) => [timeLabel(row.timestamp), optionalValue(row.vehicle_count, ' xe'),
          optionalValue(row.observed_positive), optionalValue(row.observed_negative),
          row.traffic_flow == null ? null : <strong className="sci-feature-flow-value">{optionalValue(row.traffic_flow, ' xe/phút')}</strong>,
          optionalValue(row.crossing_speed_kmh, ' km/h'),
          row.crossing_speed_samples == null ? null : `${row.crossing_speed_samples} / ${row.observed_crossings ?? 0}`,
          <span className={row.traffic_flow == null ? 'flow-partial' : 'flow-complete'}>{status[row.coverage_status]}</span>,
        ])} />
    </section> : <p>{text('No rows.', 'Không có dữ liệu.')}</p>}
    {rows.length > 0 && <MinuteFeatureTable rows={rows} timeLabel={timeLabel} text={text} number={number} />}
    {job.result.config.line && <CrossingAudit api={api} rows={rows} trajectory={trajectory} config={job.result.config}
      session={session} summary={summary} timeLabel={timeLabel} text={text} number={number} />}
  </div>
}

function CrossingAudit({ api, rows, trajectory, config, session, summary, timeLabel, text, number }) {
  const [selectedMinute, setSelectedMinute] = useState(null)
  const [seconds, setSeconds] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [trackId, setTrackId] = useState('')
  const minute = rows.find((row) => row.minute === selectedMinute) ?? rows.find((row) => row.observed_crossings > 0) ?? rows[0]
  const examples = minute?.crossing_examples ?? []
  const { line } = config
  const auditRequest = useMemo(() => line && examples.length > 0 && (summary.source_sessions?.length ?? 1) === 1 ? {
    session_id: session, coordinates: line.coordinates, columns: config.columns, timestamp_origin: config.timestamp_origin,
    timestamp_unit: config.timestamp_unit, audit_minute: minute.minute, audit_tracks: [...new Set(examples.map((event) => event.track))],
  } : null, [config, examples, line, minute, session, summary.source_sessions?.length])
  const auditView = useFeatureTrajectory(api, auditRequest, 0)
  const replay = auditView.data?.tracks
  const tracks = replay?.map((track) => ({ track_id: track.id, points: track.points.map((point) => ({
    lng: point.x, lat: point.y, seconds: point.t, segment: point.segment,
  })) }))
  const points = tracks?.flatMap((track) => track.points)
  const audit = points?.length ? {
    line: { a: { lng: line.a[0], lat: line.a[1] }, b: { lng: line.b[0], lat: line.b[1] } },
    bounds: {
      a: { lng: Math.min(line.a[0], line.b[0], ...points.map((p) => p.lng)),
        lat: Math.min(line.a[1], line.b[1], ...points.map((p) => p.lat)) },
      b: { lng: Math.max(line.a[0], line.b[0], ...points.map((p) => p.lng)),
        lat: Math.max(line.a[1], line.b[1], ...points.map((p) => p.lat)) },
    },
    trajectories: tracks,
  } : null
  useEffect(() => {
    if (!playing || seconds >= 62) return
    const timer = setTimeout(() => {
      const next = Math.min(62, seconds + 0.1 * speed)
      setSeconds(next)
      if (next >= 62) setPlaying(false)
    }, 100)
    return () => clearTimeout(timer)
  }, [playing, seconds, speed])
  return <section className="flow-preview-table-card flow-audit-panel">
    <h4>{text('Check crossings against trajectories', 'Đối chiếu phép đếm từ quỹ đạo')}</h4>
    {minute && <label className="flow-audit-minute">{text('Minute to inspect', 'Phút cần kiểm chứng')}
      <select value={minute.minute} onChange={(event) => {
        setSelectedMinute(Number(event.target.value)); setSeconds(0); setPlaying(false); setTrackId('')
      }}>
        {rows.map((row) => <option key={row.minute} value={row.minute}>{timeLabel(row.timestamp)}</option>)}
      </select></label>}
    <p className="flow-preview-notice">{text('Dots mark sampled crossings, not an independent recount.',
      'Các chấm đánh dấu lượt cắt mẫu; đây không phải phép đếm độc lập thứ hai.')}</p>
    {minute && <Table headers={['Chiều 1 (−→+)', 'Chiều 2 (+→−)', 'Lượt cắt mẫu hiển thị']}
      rows={[[minute.observed_positive ?? null, minute.observed_negative ?? null, number(examples.length)]]} />}
    {auditView.loading && <p role="status">{text('Loading sampled trajectories…', 'Đang tải quỹ đạo để phát lại…')}</p>}
    {auditView.error && <p role="alert">{text('Replay data unavailable.', 'Không tải được dữ liệu phát lại.')}</p>}
    {audit ? <>
      <TrafficFlowAuditMap audit={audit} seconds={seconds} trackId={trackId} onTrack={setTrackId} coordinates={line.coordinates}
        caption={text('Sampled trajectories of vehicles crossing A–B', 'Phát lại quỹ đạo mẫu của xe đi qua A–B')} />
      <div className="flow-audit-playback">
        <button type="button" className="flow-preview-primary" onClick={() => {
          if (seconds >= 62) setSeconds(0)
          setPlaying(!playing)
        }}>{playing ? text('Pause', 'Tạm dừng') : text('Play trajectories', 'Phát quỹ đạo')}</button>
        <label>{text('Playback speed', 'Tốc độ')}<select value={speed} onChange={(event) => setSpeed(Number(event.target.value))}>
          {[0.5, 1, 2, 4].map((value) => <option key={value} value={value}>{value}×</option>)}</select></label>
        <label>{text('Vehicle', 'Xe đang xem')}<select value={trackId} onChange={(event) => setTrackId(event.target.value)}>
          <option value="">{text('All sampled vehicles', 'Tất cả xe mẫu')}</option>
          {tracks.map((track) => <option key={track.track_id} value={track.track_id}>#{track.track_id}</option>)}</select></label>
        <strong>{seconds.toFixed(2)} s</strong>
        <input type="range" min="-2" max="62" step="0.04" value={seconds} aria-label={text('Replay time', 'Thời gian phát lại')}
          onChange={(event) => { setPlaying(false); setSeconds(Number(event.target.value)) }} />
      </div>
    </> : trajectory && line && !auditView.loading && <TrajectoryMap trajectory={trajectory} line={line}
      events={examples} coordinates={line.coordinates} text={text} />}
  </section>
}

export default function ScientistFeaturePanel({ datasetId, fileId, source, text, number, measurement, onMeasurement }) {
  const api = featureEdaService(datasetId, fileId, source.version)
  const [session, setSession] = useFeatureViewState(api, 'measurement-session', source.sessions[0]?.session_id || '')
  const [reload, refresh] = useFeatureViewState(api, 'metadata-revision', 0)
  const metadata = useFeatureMetadata(api, session, reload)
  const [columns, setColumns] = useState({})
  const isContinuousTimelines = source.profile === 'continuous_timelines'
  const isYingtian = source.profile === 'swiftraj_yingtian'
  const usesMetricCoordinates = source.profile === 'tumdot' || isContinuousTimelines || isYingtian
  const presetCoordinates = ['pneuma', 'songdo'].includes(source.profile)
    ? 'geographic' : usesMetricCoordinates ? 'metres' : ''
  const [customCoordinates, setCustomCoordinates] = useState('')
  const coordinates = presetCoordinates || customCoordinates
  const [name, setName] = useState('')
  const [saved, setSaved] = useState('')
  const [points, setPoints] = useState(blank)
  const [drawing, setDrawing] = useState(false)
  const [anchor, setAnchor] = useState(null)
  const [trajectoryRetries, setTrajectoryRetries] = useState({})
  const [road, setRoad] = useState(blank)
  const [length, setLength] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [timeOrigin, setTimeOrigin] = useState('relative')
  const [timeUnit, setTimeUnit] = useState('s')
  const [speed, setSpeed] = useState(
    usesMetricCoordinates ? 'm/s'
      : ['pneuma', 'songdo'].includes(source.profile) ? 'km/h' : '',
  )
  const [accel, setAccel] = useState(
    isYingtian || ['tumdot', 'pneuma', 'songdo'].includes(source.profile) ? 'm/s²' : '',
  )
  const [request, setRequest] = useState(() => getCompletedFeatureRequest(api))
  const [selected, setSelected] = useFeatureViewState(api, 'result-session', '')
  const [action, setAction] = useState(null)
  const restored = useRef(false)
  const run = useFeatureRun(api, request)
  const mapped = { ...metadata.data?.suggestions, ...columns }
  const { timestamp, track, x, y } = mapped
  const previewRequest = useMemo(() => (
    measurement && session && timestamp && track && x && y && coordinates
      ? { session_id: session, columns: { timestamp, track, x, y }, coordinates, timestamp_unit: timeUnit, timestamp_origin: timeOrigin }
      : null
  ), [measurement, session, timestamp, track, x, y, coordinates, timeUnit, timeOrigin])
  const preview = useFeatureTrajectory(api, previewRequest, trajectoryRetries[session] ?? 0, source.version)
  const trajectory = preview.data
  const mapLoading = metadata.loading || preview.loading
  const previousTrajectory = mapLoading && (!preview.previousCoordinates || coordinates === preview.previousCoordinates)
    ? preview.previous : null
  const validNumbers = (values) => values.every((value) => String(value).trim() && Number.isFinite(Number(value)))
  const draft = coordinates && validNumbers(points) ? {
    coordinates, a: points.slice(0, 2).map(Number), b: points.slice(2).map(Number),
  } : null
  const storedLines = metadata.data?.lines ?? []
  const savedLines = storedLines.filter((item) => item.coordinates === coordinates)
  const lineNames = new Set(storedLines.map((item) => item.name))
  const defaultName = Array.from({ length: lineNames.size + 1 }, (_, index) =>
    text('Counting line', 'Đường đếm') + ' ' + (index + 1),
  ).find((candidate) => !lineNames.has(candidate))
  const distinctEndpoints = draft && draft.a.some((value, index) => value !== draft.b[index])
  const line = distinctEndpoints ? { ...draft, name: name.trim() || defaultName } : null
  const region = validNumbers(road) ? road.map(Number) : null
  const canCalculate = Boolean(line && session && metadata.data && !metadata.loading && timestamp && track && x && y && !drawing && !action?.busy &&
    (!road.some((value) => value !== '') || region) && (!length || (region && Number(length) > 0)))
  const previewConfig = { session_ids: [session], columns: mapped, line,
    timestamp_unit: timeUnit, timestamp_origin: timeOrigin, speed_unit: speed || null, acceleration_unit: accel || null,
    frame_seconds: source.profile === 'pneuma' ? 0.04 : null, confirm_coverage: confirmed,
    road_region: region, road_length_m: length ? Number(length) : null }
  const job = run.job?.status === 'COMPLETED' ? run.job : null
  const allConfig = { ...previewConfig, session_ids: source.sessions.map((item) => item.session_id), confirm_coverage: true }
  useEffect(() => {
    if (restored.current || !metadata.data || !allConfig.session_ids.length) return
    restored.current = true
    const stored = metadata.data.active_line ?? metadata.data.lines?.at(-1)
    if (!stored) return
    const { name, a, b, coordinates, road_region, road_length_m, feature_request } = stored
    const savedConfig = {
      ...allConfig,
      ...feature_request,
      ...(isYingtian && { acceleration_unit: feature_request?.acceleration_unit ?? 'm/s²' }),
      session_ids: allConfig.session_ids,
      line: { coordinates, a, b, name },
      road_region: road_region ?? null,
      road_length_m: road_length_m ?? null,
      confirm_coverage: true,
    }
    setCustomCoordinates(coordinates)
    setName(name)
    setSaved(name)
    setPoints([...a, ...b])
    setRoad(road_region ?? blank())
    setLength(road_length_m ?? '')
    setConfirmed(true)
    setColumns(savedConfig.columns)
    setTimeUnit(savedConfig.timestamp_unit)
    setTimeOrigin(savedConfig.timestamp_origin)
    setSpeed(savedConfig.speed_unit ?? '')
    setAccel(savedConfig.acceleration_unit ?? '')
    setRequest((current) => current ?? { ...savedConfig, cached_only: true })
  }, [metadata.data, allConfig, isYingtian])
  const { cached_only: cacheOnly, ...requestedConfig } = request ?? {}
  const samePreview = request && JSON.stringify(requestedConfig) === JSON.stringify(previewConfig)
  const sameBatch = request && JSON.stringify(requestedConfig) === JSON.stringify(allConfig)
  const events = (samePreview || sameBatch) && job?.result.sessions.find((entry) => entry.session_id === session)?.crossing_examples || []
  const resultSession = (measurement && job?.result.sessions.some((entry) => entry.session_id === session) ? session : selected)
    || job?.result.sessions[0]?.session_id
  const resultSessions = job?.result.sessions ?? []
  const resultSessionIndex = resultSessions.findIndex((entry) => entry.session_id === resultSession)
  const summary = resultSessions[resultSessionIndex]
  const filename = (id) => source.sessions.find((item) => item.session_id === id)?.filename || id
  const change = (setter) => (event) => setter(event.target.value)
  const runAction = async (area, task, message) => {
    setAction({ area, busy: true })
    try { await task(); setAction({ area, message }) } catch (error) {
      const detail = error.response?.data?.detail
      setAction({ area, error: typeof detail === 'string' ? detail : detail?.[0]?.msg || text('Request failed.', 'Thao tác thất bại.') })
    }
  }
  const notice = (area) => action?.area === area && (action.error ? <p role="alert">{action.error}</p>
    : <p role="status">{action.busy ? text('Working…', 'Đang xử lý…') : action.message}</p>)
  const startDrawing = () => {
    setName(''); setPoints(blank()); setAnchor(null); setDrawing(true); setConfirmed(false); setSaved('')
  }
  const canSplit = source.profile === 'pneuma' && job && job.session_ids.length === source.sessions.length
  const supportsExperiment = ['pneuma', 'continuous_timelines', 'swiftraj_yingtian'].includes(source.profile)
  const canAggregate = supportsExperiment && job?.result.config?.line && !job.result.config.join_continuous_parts
  const coordinateLabel = isContinuousTimelines ? 'UTM 32N (m)' : coordinates === 'geographic' ? 'WGS84' : 'X / Y (m)'
  return <section className="sci-eda__understanding sci-uv sci-traffic-features">
    <h2>{text('Traffic feature engineering', 'Xây dựng đặc trưng giao thông')}</h2>
    <section className="sci-eda__section sci-feature-location">
      <h3>{text('Measurement location', 'Xác định vị trí đo')}</h3>
      {!measurement && <div className="flow-preview-notice sci-feature-location-bar">
        <div><strong>{saved || (metadata.loading ? text('Loading saved counting line…', 'Đang tải đường đếm đã lưu…')
          : metadata.error ? text('Could not load saved counting line.', 'Không tải được đường đếm đã lưu.')
            : text('No confirmed counting line', 'Chưa chốt đường đếm'))}</strong>
          {saved && <span>{filename(session)}</span>}</div>
        <button type="button" className="flow-preview-primary" onClick={() => onMeasurement(true)}>
          <MousePointer2 size={16} />{text('Open counting line workspace', 'Mở trang đo lưu lượng A–B')}</button>
      </div>}
      {measurement && <button type="button" className="btn-secondary" onClick={() => onMeasurement(false)}>
        {text('Back to traffic features', 'Quay lại xây dựng đặc trưng')}</button>}
      {measurement && <div className="flow-preview flow-preview-workspace">
        <div className="flow-preview-plot">
          <div className="flow-preview-section-title"><h4>{text('Vehicle trajectories', 'Quỹ đạo phương tiện')}</h4>
            <span className="flow-preview-badge">{coordinateLabel}</span></div>
          {mapLoading ? previousTrajectory?.tracks.length ? <>
            <TrajectoryMap trajectory={previousTrajectory} line={draft} coordinates={coordinates}
              road={region} events={[]} drawing={false} text={text} />
            <p role="status" className="flow-preview-map-help">{text(
              'Loading the selected recording. The map still shows the last loaded view.',
              'Đang tải phiên đã chọn. Bản đồ vẫn hiển thị quỹ đạo đã tải trước đó.',
            )}</p>
          </> : <div className="flow-preview-placeholder" role="status">{text('Loading sampled trajectories…', 'Đang tải quỹ đạo mẫu…')}</div>
            : metadata.error ? <p role="alert">{text('Could not load recording metadata.', 'Không tải được cấu trúc dữ liệu phiên ghi.')}{' '}
              <button type="button" className="btn-secondary" onClick={() => refresh((value) => value + 1)}>{text('Retry', 'Thử lại')}</button></p>
            : preview.error ? <p role="alert">{typeof preview.error === 'string' ? preview.error
              : text('Could not load trajectories. Check column mapping or try again.', 'Không tải được quỹ đạo. Kiểm tra ánh xạ cột hoặc thử lại.')}</p>
              : !previewRequest ? <p role="status">{isYingtian
                ? text('Select a recording with valid trajectory columns.', 'Chọn phiên ghi có dữ liệu quỹ đạo hợp lệ.')
                : text('Select a recording and map timestamp, Track ID, X and Y.',
                  'Chọn phiên ghi, hệ tọa độ và ánh xạ Thời điểm, Track ID, X và Y bên dưới.')}</p>
                : <TrajectoryMap trajectory={trajectory}
            line={draft} anchor={anchor} events={events} road={region}
            coordinates={coordinates} drawing={drawing} text={text} onPoint={(point) => {
              if (anchor) { setPoints([...anchor, ...point]); setAnchor(null); setDrawing(false) }
              else setAnchor(point)
            }} />}
          <p className="flow-preview-map-help">{drawing ? (anchor ? text('Choose point B.', 'Chọn điểm B.') : text('Choose point A.', 'Chọn điểm A.'))
            : text('Blue: sampled tracks · Yellow: A–B · Green / pink: crossing directions.',
              'Xanh lam: quỹ đạo mẫu · Vàng: A–B · Xanh lục / hồng: lượt cắt hai hướng.')}</p>
          {events.length > 0 && <details><summary>{text('Inspect crossing examples', 'Kiểm chứng các lượt cắt mẫu')} ({number(events.length)})</summary>
            <Table headers={['Track ID', text('Direction', 'Hướng'), 'X', 'Y']}
              rows={events.map((row) => [row.track, row.direction === 'positive' ? '− → +' : '+ → −', number(row.x), number(row.y)])} />
          </details>}
        </div>
        <div className="flow-preview-controls">
          <label>{text('Preview recording', 'Phiên ghi hiển thị')} <select value={session} onChange={(event) => {
            setSession(event.target.value); setDrawing(false); setAnchor(null)
          }}>{source.sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.filename}</option>)}</select></label>
          {isYingtian && <YingtianRecordingHours recording={source.sessions.find((item) => item.session_id === session)} text={text} />}
          {!presetCoordinates && <label>{text('Coordinate system', 'Hệ tọa độ')} <select value={coordinates} onChange={(event) => {
            setCustomCoordinates(event.target.value); setPoints(blank()); setRoad(blank()); setLength('')
            setAnchor(null); setDrawing(false); setConfirmed(false); setSaved(''); setName('')
          }}>
            <option value="" disabled>{text('Select coordinate system', 'Chọn hệ tọa độ')}</option>
            <option value="metres">X / Y (m)</option><option value="geographic">WGS84 (lon / lat)</option>
          </select></label>}
          <button type="button" className="flow-preview-outline" disabled={!previewRequest || preview.loading}
            onClick={() => setTrajectoryRetries((values) => ({ ...values, [session]: (values[session] ?? 0) + 1 }))}>
            {text('Reload trajectories', 'Tải lại quỹ đạo')}</button>
          <button type="button" className="flow-preview-outline" disabled={!trajectory?.tracks.length || action?.busy} onClick={startDrawing}>
            <MousePointer2 size={16} />{text('Draw A–B (2 points)', 'Vẽ đường A–B (2 điểm)')}</button>
          {savedLines.length > 0 && <label>{text('Saved lines', 'Đường đếm đã lưu')} <select
            value={savedLines.some((item) => item.name === saved) ? saved : ''} onChange={(event) => {
            const item = savedLines.find((entry) => entry.name === event.target.value)
            setSaved(event.target.value)
            setName(item?.name ?? '')
            if (item) {
              setPoints([...item.a, ...item.b]); setConfirmed(false); setDrawing(false); setAnchor(null)
              setRoad(item.road_region || blank()); setLength(item.road_length_m ?? '')
            }
          }}>
            <option value="">{text('Select a saved line', 'Chọn đường để dùng lại')}</option>
            {savedLines.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
          </select></label>}
          <div className="flow-preview-coordinates">{['A', 'B'].map((end, i) => <label key={end}>{end}
            <div>{(coordinates === 'geographic' ? [text('Longitude', 'Kinh độ'), text('Latitude', 'Vĩ độ')] : ['X', 'Y'])
              .map((axis, j) => <input key={axis} aria-label={end + ' ' + axis} placeholder={axis}
              type="number" step="any" value={points[2*i+j]} onChange={(event) => {
                setPoints(points.map((value, index) => index === 2*i+j ? event.target.value : value))
                setConfirmed(false); setSaved('')
              }} />)}</div>
          </label>)}</div>
          <button type="button" className="flow-preview-outline"
            disabled={!canCalculate || !trajectory?.tracks.length || run.busy}
            onClick={() => { setRequest(previewConfig); setSelected(session) }}>
            <Activity size={16} />{supportsExperiment
              ? text('Calculate this recording · A1–A3', 'Tính phiên đang xem · A1–A3')
              : text('Calculate this recording', 'Tính phiên đang xem')}</button>
          {source.sessions.length > 1 &&
            <button type="button" className="flow-preview-primary" disabled={!canCalculate || run.busy}
              onClick={() => { setRequest(allConfig); setSelected('') }}>
              <Activity size={16} />{text('Calculate all ', 'Tính tất cả ')}{number(source.sessions.length)}{text(' recordings', ' phiên')}
              {supportsExperiment && ' · A1–A3'}</button>}
          <button type="button" className="flow-preview-primary" disabled={!canCalculate}
            onClick={() => runAction('line', async () => {
              await api.line({ ...line, road_region: region, road_length_m: length ? Number(length) : null, feature_request: allConfig })
              setName(line.name)
              setSaved(line.name)
              setConfirmed(true)
              setSelected('')
              if (!sameBatch || (!run.busy && !job)) setRequest(allConfig)
              refresh(reload+1)
              onMeasurement(false)
            }, text('Line saved.', 'Đã lưu đường đo.'))}>{text('Confirm counting line and return', 'Chốt đường đếm và quay lại')}
            {source.sessions.length > 1 && ` · ${text('All recordings', 'Tất cả phiên')}`}
          </button>
          {savedLines.length > 0 && <button type="button" className="flow-preview-outline" disabled={!saved || action?.busy}
            onClick={() => runAction('line', async () => {
              await api.removeLine(saved)
              api.memory('completed-run', () => ({ current: null })).current = null
              setRequest(null); setSaved(''); setName(''); setPoints(blank()); setConfirmed(false); refresh(reload+1)
            }, text('Removed saved line.', 'Đã xóa đường đã lưu.'))}>{text('Delete saved line', 'Xóa đường đã lưu')}</button>}
          {notice('line')}
        </div>
      </div>}
      {measurement && metadata.data && !isYingtian &&
        (source.profile !== 'pneuma' || !timestamp || !track || !x || !y) && <div className="sci-feature-measurement-options">
        {(!presetCoordinates || Object.keys(columns).length > 0 || !timestamp || !track || !x || !y) && <details>
          <summary>{text('Column mapping and units', 'Ánh xạ cột và đơn vị')}</summary>
          <div className="sci-feature-option-fields">
            {fields.map(([key, en, vi]) => <label key={key}>{text(en, vi)}
              <select value={mapped[key] || ''} onChange={(event) => {
                setColumns({ ...columns, [key]: event.target.value }); setConfirmed(false)
              }}>
                <option value="">—</option>
                {metadata.data.columns.filter((column) => !['x', 'y'].includes(key) || !/^(dimension|rotation)_/i.test(column))
                  .map((column) => <option key={column}>{column}</option>)}
              </select></label>)}
            <label>{text('Speed unit', 'Đơn vị vận tốc')} <select value={speed} onChange={change(setSpeed)}>
              <option value="">—</option><option>m/s</option><option>km/h</option>
            </select></label>
            <label>{text('Acceleration unit', 'Đơn vị gia tốc')} <select value={accel} onChange={change(setAccel)}>
              <option value="">—</option><option>m/s²</option><option>km/h/s</option>
            </select></label>
            <label>{text('Time origin', 'Mốc thời gian')} <select value={timeOrigin} disabled={source.profile === 'songdo'} onChange={change(setTimeOrigin)}>
              <option value="relative">{text('Recording start / relative', 'Mốc phiên / thời gian tương đối')}</option>
              <option value="unix">Unix UTC</option>
            </select></label>
            <label>{text('Time unit', 'Đơn vị thời gian')} <select value={timeUnit} disabled={source.profile === 'songdo'} onChange={change(setTimeUnit)}>
              <option>s</option><option>ms</option>
            </select></label>
          </div>
        </details>}
        {source.profile !== 'pneuma' && <details>
          <summary>{text('Road segment for density (optional)', 'Đoạn đường để tính mật độ (tùy chọn)')}</summary>
          <div className="sci-feature-option-fields">
            {['X min', 'Y min', 'X max', 'Y max'].map((label, i) => <label key={label}>{label}
              <input type="number" step="any" value={road[i]} onChange={(event) => {
                setRoad(road.map((value, index) => index === i ? event.target.value : value)); setConfirmed(false)
              }} /></label>)}
            <label>{text('Measured length (m)', 'Chiều dài thực tế (m)')}
              <input type="number" min="0" step="any" value={length} onChange={change(setLength)} />
            </label>
          </div>
        </details>}
      </div>}
    </section>
    {run.restoring && <p className="sci-feature-progress" role="status">
      {text('Loading saved traffic features…', 'Đang tải kết quả đã lưu…')}
    </p>}
    {run.busy && !run.restoring && <div className="sci-feature-progress" role="status">
      <strong>{text('Calculating traffic features…', 'Đang tính các đặc trưng giao thông…')}</strong>
      <progress aria-label={text('Completed recordings', 'Tiến độ theo phiên')}
        value={run.job?.completed_sessions} max={run.job?.total_sessions || request.session_ids.length} />
      <span>{number(run.job?.completed_sessions ?? 0)} / {number(run.job?.total_sessions ?? request.session_ids.length)} {text('recordings', 'phiên')}
        {run.job && <> · {number(run.job.processed_rows)} {text('rows read', 'dòng đã đọc')}</>}</span>
    </div>}
    {run.error && <p className="flow-preview-error" role="alert">
      {typeof run.error === 'string' ? run.error : run.error?.[0]?.msg || text('Calculation failed.', 'Không tính được đặc trưng.')}
      {' '}<button type="button" className="btn-secondary" onClick={() => setRequest({ ...request })}>{text('Retry', 'Thử lại')}</button>
    </p>}
    {measurement && summary && (samePreview || sameBatch) && <section className="sci-eda__section sci-feature-preview">
      <CountingStats summary={summary} preview text={text} number={number} />
      <p className="flow-preview-notice">
        {summary.frame_seconds
          ? text('Frame interval: ', 'Khoảng cách khung hình: ') + number(summary.frame_seconds) + ' s. '
          : text('No stable frame interval detected. ', 'Không xác định được nhịp khung hình ổn định. ')}
        {text('Incomplete minutes stay blank. Zero requires verified A–B coverage.',
          'Phút thiếu dữ liệu để trống. Chỉ ghi 0 khi đã xác nhận độ phủ tại đường A–B.')}
      </p>
      <TrafficResolutionView key={job.id} enabled={canAggregate} {...{ datasetId, fileId, jobId: job.id, sessionId: resultSession, text, number }}>
        <Series key={job.id + resultSession} api={api} job={job} session={resultSession}
          profile={source.profile} recordings={source.sessions} preview trajectory={trajectory} summary={summary} text={text} number={number} />
      </TrafficResolutionView>
    </section>}
    {!measurement && <section className="sci-eda__section sci-feature-results">
      <div className="sci-feature-session-header">
        <h3>{text('Results by recording', 'Kết quả theo phiên')}</h3>
        {resultSessions.length > 0 && <label className="sci-feature-session-picker">
          <span>{text('Recording', 'Phiên ghi')}</span>
          <select value={resultSession} onChange={change(setSelected)}>
            {resultSessions.map((item) => <option key={item.session_id} value={item.session_id}>{filename(item.session_id)}</option>)}
          </select>
        </label>}
      </div>
      {!job && cacheOnly && run.missing && <div>
        <p>{text('No saved results for this counting line and recording selection.',
          'Chưa có kết quả đã lưu cho đường đếm và các phiên này.')}</p>
        <button type="button" className="flow-preview-primary" onClick={() => setRequest(requestedConfig)}>
          {text('Calculate traffic features', 'Tính đặc trưng giao thông')}
        </button>
      </div>}
      {!job ? !run.missing && !metadata.loading && !metadata.error && !run.busy && !run.error && <p>{text('Confirm the counting line to calculate features for all recordings.',
        'Chốt đường đếm để tự động tính đặc trưng cho tất cả phiên.')}</p> : <>
        <TrafficResolutionView key={job.id} enabled={canAggregate} {...{ datasetId, fileId, jobId: job.id, sessionId: resultSession, text, number }}>
          <Series key={job.id} api={api} job={job} session={resultSession}
            previousSession={resultSessions[resultSessionIndex - 1]?.session_id}
            nextSession={resultSessions[resultSessionIndex + 1]?.session_id}
            profile={source.profile} recordings={source.sessions} text={text} number={number} />
        </TrafficResolutionView>
        {resultSessions.length > 0 && <nav className="sci-feature-session-nav" aria-label={text('Recording navigation', 'Chuyển phiên ghi')}>
          <span className="sci-feature-session-count" aria-live="polite">
            {text('Session', 'Phiên')} {number(resultSessionIndex + 1)} / {number(resultSessions.length)}
          </span>
          <button type="button" className="btn-secondary" disabled={resultSessionIndex <= 0}
            onClick={() => setSelected(resultSessions[resultSessionIndex - 1].session_id)}>
            <ChevronLeft size={16} aria-hidden="true" />{text('Previous session', 'Session trước')}
          </button>
          <button type="button" className="btn-secondary" disabled={resultSessionIndex >= resultSessions.length - 1}
            onClick={() => setSelected(resultSessions[resultSessionIndex + 1].session_id)}>
            {text('Next session', 'Session sau')}<ChevronRight size={16} aria-hidden="true" />
          </button>
        </nav>}
        {canSplit && <FeatureSplitLink datasetId={datasetId} fileId={fileId} jobId={job.id} text={text} />}
      </>}
    </section>}
  </section>
}

function TrafficResolutionView({ enabled, datasetId, fileId, jobId, sessionId, text, number, children }) {
  const [resolution, setResolution] = useState('30')
  if (!enabled) return children
  return <>
    <label className="sci-feature-session-picker">
    <span>{text('View by resolution', 'Xem theo độ phân giải')}</span>
    <select value={resolution} onChange={(event) => setResolution(event.target.value)}>
      <option value="30">A1 — 30 {text('seconds', 'giây')}</option>
      <option value="60">A2 — 1 {text('minute', 'phút')}</option>
      <option value="120">A3 — 2 {text('minutes', 'phút')}</option>
    </select>
    </label>
    <InlineTemporalResults {...{ datasetId, fileId, jobId, sessionId, resolution, text, number }} />
  </>
}


function InlineTemporalResults({ datasetId, fileId, jobId, sessionId, resolution, text, number }) {
  const { pathname, search, hash } = useLocation()
  const { source, busy, error } = useTrafficTemporalAggregation(datasetId, fileId, jobId)
  if (busy) return <p role="status">{text('Loading aggregated results…', 'Đang tải kết quả tổng hợp…')}</p>
  if (error) return <p role="alert">{error}</p>
  if (!source?.ready) return <div>
    <p role="status">{text('Recalculate the count to store crossing events.',
      'Lượt cũ chưa có sự kiện qua đường đếm. Hãy tính lại lưu lượng để xem kết quả.')}</p>
    <Link className="btn-secondary"
      to={`/scientist/datasets/${datasetId}/files/${fileId}/traffic-temporal/${jobId}`}
      state={{ from: pathname + search + hash, sessionId }}>
      {text('Open temporal aggregation', 'Mở tổng hợp thời gian')}
    </Link>
  </div>

  const rows = (source.prepared ?? source.saved)?.sessions.find(row => row.id === sessionId)?.windows[resolution] ?? []
  const clock = new Intl.DateTimeFormat('vi-VN', { timeZone: source.time_zone ?? 'Europe/Athens', timeStyle: 'medium', hourCycle: 'h23' })
  const format = value => typeof value === 'number' ? `${number(value)} s` : clock.format(new Date(value))
  return <section className="flow-preview-table-card sci-feature-temporal-table">
    <div className="flow-preview-section-title">
      <h4>{text('Temporal aggregation', 'Kết quả tổng hợp thời gian')}</h4>
      <span>{number(rows.length)} {text('valid windows', 'cửa sổ hợp lệ')}</span>
    </div>
    {rows.length ? <Table headers={['#', text('Window start', 'Bắt đầu'), text('Window end', 'Kết thúc'),
      text('Volume', 'Lưu lượng đếm'), text('Flow', 'Lưu lượng quy đổi')]}
      units={[null, null, null, text('vehicles', 'xe'), text('veh/min', 'xe/phút')]}
      rows={rows.map((row, index) => [index + 1, format(row.start), format(row.end), number(row.volume), number(row.flow)])} />
      : <p role="status">{text('This recording has no valid windows at this resolution.',
        'Phiên này không có cửa sổ hợp lệ ở độ phân giải đã chọn.')}</p>}
    {(source.prepared ?? source.saved)?.summary.length === 3 && <div className="validation-actions">
      <Link className="sci-training-button"
        to={`/scientist/datasets/${datasetId}/files/${fileId}/traffic-temporal/${jobId}/input-features`}
        state={{ from: pathname + search + hash, sessionId }}>
        {text('Build input features', 'Xây dựng đặc trưng đầu vào')} <ChevronRight size={16} aria-hidden="true" />
      </Link>
    </div>}
  </section>
}

function FeatureSplitLink({ datasetId, fileId, jobId, text }) {
  const { pathname, search } = useLocation()
  const splitPath = `/scientist/datasets/${datasetId}/files/${fileId}/feature-splits/${jobId}`
  return <div className="sci-feature-session-nav sci-feature-split-actions">
    <Link className="sci-feature-split-link" state={{ from: pathname + search }}
      to={`${splitPath}/training`}>
      <Scissors size={17} aria-hidden="true" />
      {text('Split Train / Validation / Test', 'Chia Train / Validation / Test')}
      <ChevronRight size={17} aria-hidden="true" />
    </Link>
  </div>
}
