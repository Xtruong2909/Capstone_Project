import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { formatDatasetDateTime, formatTimezoneLabel } from '../../scientist/utils/formatters'

const score = value => Number.isFinite(Number(value)) && value != null
  ? Number(value).toLocaleString('vi-VN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—'

export default function AdminForecastOriginResults({ data }) {
  const predictions = data.predictions || []
  const session = data.sessions.find(row => row.session_id === data.selected_session_id)
  const activeTimeZone = data?.timezone || data?.timestamp_timezone || session?.timezone || 'Europe/Athens'
  const tzLabel = formatTimezoneLabel(activeTimeZone)
  const chartData = predictions.map(row => ({ ...row, label: `+${row.horizon_minutes} phút` }))
  if (!predictions.length) return <div className="adm-panel exp-stat-empty" role="status">{data.message || 'Phiên này chưa có thời gian gốc Test hợp lệ.'}</div>
  return <>
    <section className="adm-panel">
      <header className="exp-stat-section-head"><div><h3>Dự báo theo thời gian gốc</h3>
        <p>{session?.filename} · {data.origins.length} thời gian gốc hợp lệ · Đơn vị: xe/phút.</p>
      </div><span className="exp-stat-test">RANDOM FOREST</span></header>
      <div className="exp-stat-table-wrap"><table className="exp-stat-table origin-table">
        <thead><tr><th>Mốc dự báo</th><th>Thời gian gốc ({tzLabel})</th><th>Thời điểm cần dự báo ({tzLabel})</th><th className="exp-stat-number">Thực tế</th><th className="exp-stat-number">Dự báo</th><th className="exp-stat-number">Sai số tuyệt đối</th></tr></thead>
        <tbody>{predictions.map(row => <tr key={row.horizon_minutes}>
          <td><span className={`exp-stat-horizon exp-stat-horizon--${row.horizon_minutes}`}>+{row.horizon_minutes} phút</span></td>
          <td>{formatDatasetDateTime(row.origin_time, activeTimeZone)}</td><td>{formatDatasetDateTime(row.target_time, activeTimeZone)}</td>
          <td className="exp-stat-number">{score(row.actual)}</td><td className="exp-stat-number">{score(row.predicted)}</td><td className="exp-stat-number">{score(row.absolute_error)}</td>
        </tr>)}</tbody>
      </table></div>
    </section>
    <section className="adm-panel">
      <header className="exp-stat-section-head"><div><h3>Sai số tuyệt đối theo mốc dự báo</h3>
        <p>Mỗi cột biểu diễn sai số của một dự báo tại thời gian gốc đang chọn. Đơn vị: xe/phút.</p></div></header>
      <div className="origin-chart" role="img" aria-label="Biểu đồ sai số tuyệt đối tại các mốc cộng một, ba và năm phút">
        <ResponsiveContainer width="100%" height="100%"><BarChart data={chartData} margin={{ top: 28, right: 24, bottom: 8, left: 12 }}>
          <CartesianGrid strokeDasharray="4 4" vertical={false} stroke="#e3ebf5" />
          <XAxis dataKey="label" tickLine={false} axisLine={false} /><YAxis tickLine={false} axisLine={false} />
          <Tooltip formatter={value => [score(value), 'Sai số tuyệt đối (xe/phút)']} />
          <Bar dataKey="absolute_error" fill="#e88634" radius={[6, 6, 0, 0]} maxBarSize={88}>
            <LabelList dataKey="absolute_error" position="top" formatter={score} />
          </Bar>
        </BarChart></ResponsiveContainer>
      </div>
    </section>
    <section className="adm-panel">
      <header className="exp-stat-section-head"><div><h3>MAE và RMSE của phiên đang chọn</h3>
        <p>Tính trên toàn bộ thời gian gốc Test hợp lệ của {session?.filename}. Đơn vị: xe/phút.</p></div></header>
      <div className="exp-stat-table-wrap"><table className="exp-stat-table">
        <thead><tr><th>Mốc dự báo</th><th className="exp-stat-number">MAE</th><th className="exp-stat-number">RMSE</th><th className="exp-stat-number">Số mẫu</th></tr></thead>
        <tbody>{data.session_metrics.map(row => <tr key={row.horizon_minutes}>
          <td><span className={`exp-stat-horizon exp-stat-horizon--${row.horizon_minutes}`}>+{row.horizon_minutes} phút</span></td>
          <td className="exp-stat-number">{score(row.mae)}</td><td className="exp-stat-number">{score(row.rmse)}</td><td className="exp-stat-number">{row.sample_count}</td>
        </tr>)}</tbody>
      </table></div>
    </section>
  </>
}
