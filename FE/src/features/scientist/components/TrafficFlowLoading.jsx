export default function TrafficFlowLoading() {
  return <section className="flow-preview-workspace flow-preview-workspace--loading" aria-busy="true" aria-label="Đang tải dữ liệu Traffic Flow">
    <div className="flow-preview-plot">
      <div className="flow-preview-section-title"><h2>Quỹ đạo phương tiện</h2><span className="flow-preview-badge">Đang đọc dữ liệu</span></div>
      <div className="flow-preview-placeholder" role="status">Đang tải quỹ đạo của batch…</div>
      <p className="flow-preview-map-help">Đường A–B được dùng chung cho các phiên của batch.</p>
    </div>
    <div className="flow-preview-controls" aria-hidden="true">
      <label>Session ghi hình<div className="flow-preview-skeleton-line" /></label>
      <div className="flow-preview-skeleton-line flow-preview-skeleton-line--short" />
      <p className="flow-preview-shared-line">Đang tải danh sách phiên và đường đếm đã lưu.</p>
      <div className="flow-preview-skeleton-line" />
      <div className="flow-preview-skeleton-line" />
    </div>
  </section>
}
