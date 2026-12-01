import { Activity, ArrowLeft, FlaskConical } from 'lucide-react'
import { Link } from 'react-router-dom'

export default function TrafficFlowPageFrame({ groupId, batchName, notice, children }) {
  return <div className="flow-preview">
    <header className="flow-preview-header">
      <Link to={groupId ? `/scientist/datasets/groups/${groupId}/train` : '/'}><ArrowLeft size={17} /> {groupId ? 'Chuẩn bị dữ liệu' : 'Trang chủ'}</Link>
      <span><FlaskConical size={16} /> DATA SCIENCE</span>
    </header>
    <section className="flow-preview-intro">
      <div className="flow-preview-intro-icon"><Activity size={26} /></div>
      <div><p className="flow-eyebrow">DATA SCIENCE WORKFLOW</p>
        <h1>Bước 1: Traffic Flow</h1>
        <p>{batchName || 'Batch'} · Lưu lượng và vận tốc qua đường đếm A–B.</p>
      </div>
    </section>
    <div className="flow-preview-notice">{notice || 'Đường A–B đề xuất là ví dụ. Hãy chọn đúng mặt cắt cần đếm rồi chốt đường cho batch.'}</div>
    {children}
  </div>
}
