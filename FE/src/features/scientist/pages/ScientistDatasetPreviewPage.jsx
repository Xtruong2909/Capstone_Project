import { useLayoutEffect, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, ChevronLeft, ChevronRight, RefreshCw } from 'lucide-react'
import { useDatasetPreview } from '../../../hooks/useScientistData'
import { formatBytes, formatNumber } from '../utils/formatters'

const TRAJECTORY_POINT_LABELS = ['X (m)', 'Y (m)', 'Tốc độ (km/h)', 'Gia tốc dọc (m/s²)', 'Gia tốc ngang (m/s²)', 'Thời gian (s)']
const MAYFLY_COLUMN_TYPES = {
  timestamp: 'datetime',
  detector_id: 'string',
  traffic_volume: 'integer',
  occupancy: 'float',
  latitude: 'float',
  longitude: 'float',
}
// Match the logical types in the SWIFTraj-Yingtian EDA profile; CSV cells remain unchanged.
const YINGTIAN_COLUMN_TYPES = {
  vehicle_id: 'integer',
  vehicle_class: 'string',
  vehicle_width: 'float',
  vehicle_length: 'float',
  frame_index: 'integer',
  frenet_s: 'float',
  frenet_d: 'float',
  frenet_s_speed: 'float',
  frenet_d_speed: 'float',
  frenet_s_accel: 'float',
  frenet_d_accel: 'float',
  lane_id: 'integer',
  pixel_x: 'float',
  pixel_y: 'float',
  ground_x: 'float',
  ground_y: 'float',
  pixel_corners: 'string',
  ground_corners: 'string',
  is_imputed: 'boolean',
}
const INGOLSTADT_COLUMN_TYPES = {
  timestep: 'float',
  track_id: 'string',
  category: 'string',
  x_local: 'float',
  y_local: 'float',
  length: 'float',
  width: 'float',
  vel_x_glob: 'float',
  vel_y_glob: 'float',
  abs_velocity: 'float',
  x_glob_utm32n: 'float',
  y_glob_utm32n: 'float',
  rotation: 'float',
}
const INGOLSTADT_COLUMN_UNITS = {
  timestep: 's',
  x_local: 'm',
  y_local: 'm',
  length: 'm',
  width: 'm',
  vel_x_glob: 'm/s',
  vel_y_glob: 'm/s',
  abs_velocity: 'm/s',
  x_glob_utm32n: 'm',
  y_glob_utm32n: 'm',
}

function TrajectoryPoints({ row }) {
  const points = row.trajectory_preview ?? []
  const count = row['Trajectory points']
  if (!points.length) return count ?? '—'

  return <details>
    <summary style={{ cursor: 'pointer' }}>Xem điểm ({count ?? '?'})</summary>
    <p>Hiển thị {points.length} điểm đầu trong CSV.</p>
    <table>
      <thead><tr>{TRAJECTORY_POINT_LABELS.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{points.map((point, index) => <tr key={index}>{point.map((value, field) =>
        <td key={TRAJECTORY_POINT_LABELS[field]}>{value ?? '—'}</td>)}</tr>)}</tbody>
    </table>
  </details>
}

export default function ScientistDatasetPreviewPage() {
  const { datasetId, fileId, sessionId } = useParams()
  const [searchParams] = useSearchParams()
  const groupId = searchParams.get('groupId')
  const groupQuery = groupId ? `?groupId=${encodeURIComponent(groupId)}` : ''
  const basePath = `/scientist/datasets/${datasetId}/files/${fileId}`
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const pendingScrollPosition = useRef(null)
  const { preview, isLoading, error, reload } = useDatasetPreview(datasetId, fileId, {
    sessionId, page, pageSize, representation: searchParams.get('representation') === 'raw' ? 'raw' : 'normalized',
  })
  const columns = preview?.columns || []
  const columnNames = new Set(columns.map(({ name }) => name.toLowerCase()))
  const logicalTypes = [MAYFLY_COLUMN_TYPES, YINGTIAN_COLUMN_TYPES, INGOLSTADT_COLUMN_TYPES].find(types =>
    columnNames.size === columns.length &&
    columns.length === Object.keys(types).length &&
    Object.keys(types).every(name => columnNames.has(name)))
  const schemaColumns = logicalTypes
    ? columns.map(column => ({
      ...column,
      type: logicalTypes[column.name.toLowerCase()],
      unit: logicalTypes === INGOLSTADT_COLUMN_TYPES ? INGOLSTADT_COLUMN_UNITS[column.name.toLowerCase()] : undefined,
    }))
    : columns
  const rows = preview?.rows || []
  const pagination = preview?.pagination
  const totalRows = pagination?.total_rows
  const isTrajectorySummary = preview?.detected_structure === 'cityartery_tracks'
  const visibleWarnings = (preview?.warnings || []).filter((warning) =>
    !warning.startsWith('Đã bỏ qua ô rỗng cuối dòng'))

  useLayoutEffect(() => {
    if (pendingScrollPosition.current == null) return
    window.scrollTo({ top: pendingScrollPosition.current, left: window.scrollX, behavior: 'instant' })
    pendingScrollPosition.current = null
  }, [page])

  const changePage = (nextPage) => {
    pendingScrollPosition.current = window.scrollY
    setPage(nextPage)
  }

  return <div className="sci-page">
    <Link className="sci-back" to={`${basePath}${groupQuery}`}><ArrowLeft size={16} /> Quay lại danh sách sessions</Link>
    <section className="admin-card" style={{ marginTop: '1rem' }}>
      <div className="admin-card__header"><div>
        <h2 className="admin-card__title">{preview?.dataset_name || 'Xem trước Recording Session'}</h2>
        <p className="admin-card__subtitle">{preview?.original_filename || `Session ${sessionId}`}</p>
      </div></div>
      <div className="sci-card-body">
        <div className="sci-params-bar">
          <span>Session: {sessionId}</span>
          <div className="sci-params-bar__actions">
            <button type="button" className="btn-secondary" onClick={reload} disabled={isLoading}><RefreshCw size={14} /> Làm mới</button>
          </div>
        </div>
        {isLoading && <div className="sci-state"><div className="sci-spinner" /> Đang tải preview…</div>}
        {!isLoading && error && <div className="sci-state sci-state--error" role="alert">{error}</div>}
        {!isLoading && !error && preview && <>
          {isTrajectorySummary && <p className="sci-meta">
            Mỗi dòng là một quỹ đạo. Chọn “Xem điểm” để xem tọa độ, tốc độ, gia tốc và thời gian. Dấu “-” ở cổng và giờ vào/ra là giá trị chưa được ghi trong CSV gốc.
          </p>}
          <div className="sci-meta"><span>Định dạng: {preview.file_format?.toUpperCase()}</span>
            <span>Kích thước: {formatBytes(preview.file_size)}</span>
            <span>Số cột: {preview.total_columns ?? columns.length}</span>
            <span>Số dòng: {pagination?.row_count_pending ? 'Đang đếm…' : totalRows == null ? 'Chưa xác định' : formatNumber(totalRows)}</span></div>
          {visibleWarnings.map((warning, index) => <div className="sci-warning" key={index}>{warning}</div>)}
          <div className="sci-preview-columns"><strong>Cấu trúc cột</strong><div className="sci-chips">
            {schemaColumns.map((column) => <span className="sci-chip" data-type={column.type?.toLowerCase()} key={column.name}>
              <span className="sci-chip__name" title={column.name}>{column.name}</span><small>{column.type}{column.unit ? ` · ${column.unit}` : ''}</small>
            </span>)}
          </div></div>
          {rows.length === 0 ? <div className="sci-state">Session này chưa có dòng dữ liệu để xem trước.</div> : <>
            <div className="sci-table-wrap"><table className="sci-table"><thead><tr><th>#</th>{columns.map((column) => <th key={column.name}>{column.name}</th>)}</tr></thead>
              <tbody>{rows.map((row, index) => <tr key={`${page}:${index}`}><td>{(page - 1) * pageSize + index + 1}</td>
                {columns.map((column) => <td key={column.name}>{isTrajectorySummary && column.name === 'Trajectory points'
                  ? <TrajectoryPoints row={row} />
                  : row[column.name] == null ? '—' : String(row[column.name])}</td>)}</tr>)}</tbody></table></div>
            <div className="sci-pager"><div className="sci-pager__summary"><label htmlFor="sci-page-size">Dòng/trang</label>
              <select id="sci-page-size" className="sci-dataset-select" value={pageSize} onChange={(event) => { setPageSize(Number(event.target.value)); setPage(1) }}>
                {[10, 20, 50, 100].map((size) => <option key={size} value={size}>{size}</option>)}
              </select><span>Trang {page}{totalRows != null ? ` / ${Math.max(1, Math.ceil(totalRows / pageSize))}` : ''}</span></div>
              <div className="sci-pager__controls"><button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => changePage(page - 1)}><ChevronLeft size={14} /> Trước</button>
                <button type="button" className="btn-secondary" disabled={!pagination?.has_more} onClick={() => changePage(page + 1)}>Sau <ChevronRight size={14} /></button></div></div>
          </>}
        </>}
      </div>
    </section>
  </div>
}
