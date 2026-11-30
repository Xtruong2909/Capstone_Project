const number = (value) => new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 }).format(value)
const STATUS_LABELS = { pending: 'Chờ xử lý', processing: 'Đang tính…', cancelled: 'Đã dừng', error: 'Lỗi' }

export default function TrafficFlowSessionResults({ entries, progress, selectedId, onSelect, onStop, onRetry }) {
  if (!entries.length) return null
  const successful = entries.filter((entry) => entry.status === 'complete').length
  const failed = entries.filter((entry) => entry.status === 'error').length
  return <section className="flow-preview-table-card flow-preview-batch">
    <div className="flow-preview-section-title"><div><span>02 / TOÀN BỘ PHIÊN · BATCH 01</span><h2>Một đường đếm chung cho các phiên</h2></div>
      {progress.running && <button type="button" className="flow-preview-outline" onClick={onStop}>Dừng tính</button>}
      {!progress.running && failed > 0 && <button type="button" className="flow-preview-outline" onClick={onRetry}>Thử lại {failed} phiên lỗi</button>}
    </div>
    <div className="flow-preview-batch-progress" role="status">
      <strong>{progress.completed}/{progress.total} phiên đã xử lý</strong>
      <span>{progress.running ? 'Đang tính lần lượt bằng cùng tọa độ A–B…' : `${successful} thành công · ${failed} lỗi${progress.completed < progress.total ? ' · Đã dừng' : ''}`}</span>
      <progress value={progress.completed} max={progress.total} aria-label="Tiến độ tính tất cả phiên" />
    </div>
    <p className="flow-preview-map-help">Lưu lượng TB = tổng lượt của các phút đủ mốc thời gian / số phút đó, theo cả hai chiều. Tổng lượt và vận tốc TB dùng cả phút chưa đầy đủ; vận tốc được tính theo từng lượt có speed hợp lệ, không lấy trung bình các trung bình phút. Kiểm tra tọa độ chỉ phát hiện đường nằm ngoài phạm vi dữ liệu.</p>
    <div className="flow-preview-table-scroll"><table><thead><tr><th>Phiên ghi hình</th><th>Trạng thái</th><th>Tổng lượt</th><th>Phút đủ mốc</th><th>Lưu lượng TB</th><th>Vận tốc TB</th><th>Lượt có vận tốc</th><th>Chi tiết</th></tr></thead>
      <tbody>{entries.map((entry) => {
        const outside = entry.result?.line_intersects_observed_extent === false
        return <tr key={entry.session.id} className={entry.session.id === selectedId ? 'flow-preview-selected' : ''}>
          <td>{entry.session.filename}</td>
          <td>{entry.status === 'complete' ? <span className={outside ? 'flow-partial' : 'flow-complete'}>{outside ? 'Ngoài phạm vi dữ liệu' : 'Đã tính'}</span> : STATUS_LABELS[entry.status]}{entry.error && <small className="flow-preview-session-error">{typeof entry.error === 'string' ? entry.error : 'Đường đếm không hợp lệ'}</small>}</td>
          <td>{entry.result && !outside ? number(entry.total) : '—'}</td>
          <td>{entry.result && !outside ? `${entry.completeMinutes} / ${entry.result.minutes.length}` : '—'}</td>
          <td>{entry.meanFlow == null ? '—' : `${number(entry.meanFlow)} xe/phút`}</td>
          <td>{entry.meanSpeed == null ? '—' : `${number(entry.meanSpeed)} km/h`}</td>
          <td>{entry.result && !outside ? `${entry.speedSamples} / ${entry.total}` : '—'}</td>
          <td><button type="button" className="flow-preview-link" disabled={progress.running || !entry.result} onClick={() => onSelect(entry.session.id)}>{entry.session.id === selectedId ? 'Đang xem' : 'Xem phiên'}</button></td>
        </tr>
      })}</tbody></table></div>
  </section>
}
