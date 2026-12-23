import { Activity, MousePointer2 } from 'lucide-react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { useBatchTrafficFlow } from '../../../hooks/useBatchTrafficFlow'
import { useTrafficFlowPreview } from '../../../hooks/useTrafficFlowPreview'
import TrafficCountingMap from '../components/TrafficCountingMap'
import TrafficFlowSessionResults from '../components/TrafficFlowSessionResults'
import TrafficFlowAuditPanel from '../components/TrafficFlowAuditPanel'
import TrafficSpeedChart from '../components/TrafficSpeedChart'
import LineChart from '../components/LineChart'
import TrafficFlowPageFrame from '../components/TrafficFlowPageFrame'
import TrafficFlowLoading from '../components/TrafficFlowLoading'
import { formatDatasetTime, formatTimezoneLabel } from '../utils/formatters'
import './TrafficFlowPreviewPage.css'

const number = (value) => new Intl.NumberFormat('vi-VN').format(value)
const speed = (value) => value == null ? '—' : `${new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 }).format(value)} km/h`

export default function TrafficFlowPreviewPage() {
  const { groupId } = useParams()
  return <BatchTrafficFlowPage key={groupId || 'local'} groupId={groupId} />
}

function BatchTrafficFlowPage({ groupId }) {
  const batch = useBatchTrafficFlow(groupId)
  const { state } = useLocation()
  const batchName = state?.batchName
  if (batch.loading || batch.loadError) return <TrafficFlowPageFrame groupId={groupId} batchName={batchName}>
    {batch.loadError ? <div className="flow-preview-error" role="alert">{batch.loadError} <button type="button" onClick={batch.reload}>Thử lại</button></div> : <TrafficFlowLoading />}
  </TrafficFlowPageFrame>
  return <TrafficFlowWorkspace key={groupId || 'local'} groupId={groupId} batch={batch} batchName={batchName} />
}

function TrafficFlowWorkspace({ groupId, batch, batchName }) {
  const view = useTrafficFlowPreview(groupId, batch.saved?.counting_line)
  const navigate = useNavigate()
  const { source, result, rows } = view
  const busy = view.isLoading || view.isCalculating || view.batchProgress.running || batch.busy
  const preparationPath = `/scientist/datasets/groups/${groupId}/train`
  const coordinateSystem = result?.coordinate_system || source?.coordinate_system || 'wgs84'
  const isLocalMeters = coordinateSystem === 'local_meters'
  const activeTimeZone = result?.timezone || source?.timezone || 'UTC'
  const tzLabel = formatTimezoneLabel(activeTimeZone)
  const clock = (value) => formatDatasetTime(value, activeTimeZone, { includeSeconds: true })
  return <TrafficFlowPageFrame groupId={groupId} batchName={source?.batch_name || batchName} notice={batch.saved?.counting_line
      ? 'Đang mở đường A–B đã lưu của batch. Nếu đổi đường, hãy chốt lại để tạo chuỗi Traffic Flow mới.'
      : null}>
    {view.error && <div className="flow-preview-error" role="alert">{typeof view.error === 'string' ? view.error : 'Đường đếm không hợp lệ. Hãy đặt hai đầu khác nhau, dài 2–1.000 m.'}</div>}
    {view.isLoading && !source && !view.error && <TrafficFlowLoading />}
    {source && <>
      <section className="flow-preview-workspace" aria-busy={view.isSwitching}><div className="flow-preview-plot">
        <div className="flow-preview-section-title"><div><h2>Quỹ đạo phương tiện</h2></div><span className="flow-preview-badge">Parquet thật · {number(source.observation_count)} điểm</span></div>
        <TrafficCountingMap source={source} line={view.line} anchor={view.anchor} isDrawing={view.isDrawing} onPoint={view.selectPoint} />
        <p className="flow-preview-map-help">{view.isDrawing ? view.anchor ? 'Chọn điểm B để hoàn tất đường đếm.' : 'Chọn điểm A, sau đó điểm B trên sơ đồ.' : 'Đường vàng A–B là đường đếm. Các nét xanh là quỹ đạo mẫu; phép tính dùng toàn bộ điểm hợp lệ.'}</p>
      </div><div className="flow-preview-controls">
        <label>Session ghi hình<select value={view.isSwitching ? view.sessionId : source.session.id} disabled={view.batchProgress.running || batch.busy} onChange={(event) => view.setSessionId(event.target.value)}>
          {source.sessions.map((session) => <option key={session.id} value={session.id}>{session.filename}</option>)}
        </select></label>
        {view.isSwitching && <p className="flow-preview-session-loading" role="status">Đang mở {view.pendingSession?.filename || 'phiên đã chọn'}… Dữ liệu đang hiển thị vẫn thuộc {source.session.filename}.</p>}
        <p>{source.session.dataset_name} · {number(source.track_count)} xe riêng biệt</p>
        <button type="button" className="flow-preview-outline" onClick={view.startDrawing} disabled={busy}><MousePointer2 size={17} /> Vẽ lại đường đếm (2 điểm)</button>
        <button type="button" className="flow-preview-link" onClick={() => view.changeLine(source.suggested_line)} disabled={busy}>Dùng đường ví dụ của phiên này cho tất cả</button>
        {view.line && <div className="flow-preview-coordinates">{['a', 'b'].map((endpoint) => <label key={endpoint}>Điểm {endpoint.toUpperCase()} — {isLocalMeters ? 'Y (m) / X (m)' : 'vĩ độ / kinh độ'}<div>
          {['lat', 'lng'].map((field) => <input key={field} aria-label={`${endpoint.toUpperCase()} ${isLocalMeters ? (field === 'lat' ? 'Y (m)' : 'X (m)') : field}`} type="number" step={isLocalMeters ? '0.1' : '0.000001'}
            value={view.line[endpoint][field]} disabled={busy} onChange={(event) => { if (event.target.value !== '') view.changeLine({ ...view.line, [endpoint]: { ...view.line[endpoint], [field]: Number(event.target.value) } }) }} />)}
        </div></label>)}</div>}
        <button type="button" className="flow-preview-primary" disabled={busy || view.isDrawing} onClick={view.calculateAll}><Activity size={17} />{view.batchProgress.running ? `Đang tính ${view.batchProgress.completed}/${view.batchProgress.total} phiên…` : `Tính tất cả ${source.sessions.length} phiên`}</button>
        {groupId && <button type="button" className="flow-preview-primary" disabled={busy || view.isDrawing || !view.line} onClick={async () => {
          if (await batch.save(view.line)) navigate(preparationPath)
        }}>{batch.busy ? 'Đang lưu…' : 'Chốt đường đếm và tạo Traffic Flow cho batch'}</button>}
        {batch.error && <p role="alert" className="flow-preview-error">{batch.error}</p>}
      </div></section>
      {view.isCalculating && !view.isSwitching && <div className="flow-preview-loading" role="status">Đang xác định giao cắt trên toàn bộ quỹ đạo…</div>}
      <TrafficFlowSessionResults entries={view.sessionResults} progress={view.batchProgress} selectedId={source.session.id} onSelect={view.setSessionId} onStop={view.stopBatch} onRetry={view.retryFailed} />
      {result && <>
        {!result.line_intersects_observed_extent && <div className="flow-preview-notice">Đường A–B nằm ngoài phạm vi tọa độ của phiên này. Không diễn giải thành lưu lượng 0 xe/phút.</div>}
        <section className="flow-preview-stats flow-preview-stats--four"><article><span>Lượt qua đường · cả hai chiều</span><strong>{result.line_intersects_observed_extent ? number(view.total) : '—'}</strong><small>Trong phiên đang xem: {source.session.filename}</small></article><article><span>Vận tốc TB qua A–B · cả hai chiều</span><strong className="flow-preview-speed-value">{speed(view.selectedSpeed.meanSpeed)}</strong><small>{view.selectedSpeed.speedSamples}/{view.total} lượt có vận tốc hợp lệ · gồm cả phút chưa đầy đủ</small></article><article><span>Phút đủ mốc thời gian</span><strong>{rows.filter((row) => row.complete).length}<small> / {rows.length}</small></strong><small>Phút thiếu mốc thời gian không quy thành 0 xe/phút</small></article><article><span>Đoạn đổi phía bị loại</span><strong>{result.rejected_segments}</strong><small>Gián đoạn hoặc dịch chuyển không hợp lý</small></article></section>
        <section className="flow-preview-chart-grid"><article><h2>Xe xuất hiện trong vùng</h2><p>Một xe có thể xuất hiện ở nhiều phút liên tiếp.</p><LineChart title="Vehicle Count" unit="xe quan sát" labels={rows.map((row) => row.timestamp)} values={rows.map((row) => row.vehicle_count)} color="#60a5fa" /></article><article><h2>Xe vượt đường đếm</h2><p>Chỉ tính lượt giao cắt; đơn vị xe/phút.</p><LineChart title="Traffic Flow qua đường đếm" unit="xe/phút" labels={rows.map((row) => row.timestamp)} values={rows.map((row) => row.displayedFlow)} color="#245fe0" /></article></section>
        <TrafficSpeedChart rows={rows} summary={view.selectedSpeed} />
        <section className="flow-preview-table-card"><div className="flow-preview-section-title"><div><h2>Hai đại lượng, hai cách đếm</h2></div><small>Giờ {tzLabel} · {number(result.computation_ms)} ms tính toán</small></div>
          <div className="flow-preview-table-scroll"><table><thead><tr><th>Thời điểm</th><th>Xe trong vùng</th><th>Chiều 1 (−→+)</th><th>Chiều 2 (+→−)</th><th>Lưu lượng · cả hai chiều</th><th>Vận tốc TB · cả hai chiều</th><th>Lượt có vận tốc</th><th>Mốc thời gian</th></tr></thead><tbody>{rows.map((row) => <tr key={row.timestamp}><td>{clock(row.timestamp)}</td><td>{row.vehicle_count} xe</td><td>{row.a_to_b}</td><td>{row.b_to_a}</td><td><strong>{!result.line_intersects_observed_extent ? 'Ngoài phạm vi' : row.displayedFlow == null ? 'Chưa đủ phút' : `${row.displayedFlow} xe/phút`}</strong></td><td>{speed(row.displayedSpeed)}</td><td>{row.displayedSpeedSamples} / {row.displayedCrossings}</td><td><span className={row.complete ? 'flow-complete' : 'flow-partial'}>{row.complete ? 'Đủ phút' : 'Không đầy đủ'}</span></td></tr>)}</tbody></table></div>
        </section>
        <TrafficFlowAuditPanel key={`${result.session_id}:${result.algorithm_version}:${JSON.stringify(result.line)}`} result={result} groupId={groupId} timeZone={activeTimeZone} />
      </>}
    </>}
    <footer>{groupId ? 'Sau khi tính xong Traffic Flow: tạo lag features → chia Train / Validation / Test → huấn luyện và đánh giá.' : 'Chọn đúng mặt cắt qua các ngày trước khi dùng Traffic Flow cho nghiên cứu.'}</footer>
  </TrafficFlowPageFrame>
}
