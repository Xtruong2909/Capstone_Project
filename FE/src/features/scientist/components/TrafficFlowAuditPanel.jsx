import { useTrafficFlowAudit } from '../../../hooks/useTrafficFlowAudit'
import TrafficFlowAuditMap from './TrafficFlowAuditMap'

const clock = (value) => new Date(value).toLocaleTimeString('vi-VN', { timeZone: 'Europe/Athens', hour12: false })

export default function TrafficFlowAuditPanel({ result, groupId }) {
  const view = useTrafficFlowAudit(result, groupId)
  const { audit } = view
  return <section className="flow-preview-table-card flow-audit-panel" id="flow-count-audit">
    <div className="flow-preview-section-title"><div><h2>Đối chiếu phép đếm từ quỹ đạo</h2></div><span className={audit?.reference_matches ? 'flow-complete' : 'flow-partial'}>{audit ? audit.reference_matches ? 'Khớp đối chiếu hình học' : 'Cần kiểm tra chênh lệch' : 'Đang kiểm tra'}</span></div>
    <p className="flow-audit-explanation">Dùng track_id, tọa độ và thời gian trong file để kiểm tra từng lượt xe cắt đoạn A–B. Hai cách tính đối chiếu mã xe, thời điểm, chiều và tổng lượt trong phút. Có thể phát lại quỹ đạo để rà soát trực tiếp các điểm dữ liệu.</p>
    <label className="flow-audit-minute">Phút cần kiểm chứng<select value={view.minute} onChange={(event) => view.setMinute(event.target.value)}>
      {result.minutes.map((row) => <option key={row.timestamp} value={row.timestamp}>{clock(row.timestamp)}{row.complete ? '' : ' · Chưa đủ phút'}</option>)}
    </select></label>
    {view.loading && <div className="flow-preview-loading" role="status">Đang lấy toàn bộ điểm gần đường đếm và kiểm tra bằng thuật toán đối chiếu…</div>}
    {view.error && <div role="alert" className="flow-preview-error">{view.error}<button type="button" className="flow-preview-link" onClick={view.reloadAudit}>Tải lại kiểm chứng</button></div>}
    {audit && <>
      <div className="flow-preview-notice">Kiểm chứng trên file: <strong>{audit.reference_matches ? 'Hai cách tính khớp từng lượt, thời điểm và chiều trên phút này.' : 'Hai cách tính chưa khớp — cần kiểm tra kết quả.'}</strong> Kết luận áp dụng cho dữ liệu đầu vào, đường A–B và quy tắc đếm đang chọn. Phiên bản: {audit.algorithm_version}.</div>
      <div className="flow-preview-table-scroll"><table><thead><tr><th>Chiều</th><th>Bộ đếm</th><th>Cách tính đối chiếu</th><th>Chênh lệch</th></tr></thead><tbody>
        <tr><td>Chiều 1 (−→+)</td><td>{audit.minute.a_to_b}</td><td>{audit.reference_a_to_b}</td><td>{audit.minute.a_to_b-audit.reference_a_to_b}</td></tr>
        <tr><td>Chiều 2 (+→−)</td><td>{audit.minute.b_to_a}</td><td>{audit.reference_b_to_a}</td><td>{audit.minute.b_to_a-audit.reference_b_to_a}</td></tr>
      </tbody></table></div>
      <TrafficFlowAuditMap audit={audit} seconds={view.seconds} trackId={view.trackId} onTrack={view.setTrackId} />
      <div className="flow-audit-playback">
        <button type="button" className="flow-preview-primary" onClick={() => { if (view.seconds >= 62) view.setSeconds(0); view.setPlaying(!view.playing) }}>{view.playing ? 'Tạm dừng' : 'Phát quỹ đạo'}</button>
        <label>Tốc độ<select value={view.speed} onChange={(event) => view.setSpeed(Number(event.target.value))}><option value="0.5">0,5×</option><option value="1">1×</option><option value="2">2×</option><option value="4">4×</option></select></label>
        <label>Xe đang xem<select value={view.trackId} onChange={(event) => view.setTrackId(event.target.value)}><option value="">Tất cả xe gần đường đếm</option>{audit.trajectories.map((track) => <option key={track.track_id} value={track.track_id}>Xe #{track.track_id}</option>)}</select></label>
        <strong>{clock(new Date(new Date(view.minute).getTime()+view.seconds*1000))} · {view.seconds.toFixed(2)} s</strong>
        <input type="range" min="-2" max="62" step="0.04" value={view.seconds} aria-label="Thời gian phát lại quỹ đạo" onChange={(event) => { view.setPlaying(false); view.setSeconds(Number(event.target.value)) }} />
      </div>
      <p className="flow-preview-map-help">Chấm xanh là vị trí xe; nét vàng là A–B. Cửa sổ có thêm 2 giây trước/sau để kiểm tra lượt sát ranh giới. Chỉ đếm lượt từ giây 0 đến trước giây 60. Không nối quỹ đạo qua khoảng trống trên 2 giây.</p>
    </>}
  </section>
}
