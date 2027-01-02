export const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 })
export const duration = seconds => {
  const minutes = Math.floor(seconds / 60)
  const remainder = seconds % 60
  return [minutes && `${number.format(minutes)} phút`, remainder && `${remainder} giây`].filter(Boolean).join(' ') || '0 giây'
}
export const timeLabel = (value, timeZone = 'Europe/Athens') => typeof value === 'number'
  ? [Math.floor(value / 3600), Math.floor(value / 60) % 60, value % 60].map(part => String(part).padStart(2, '0')).join(':')
  : new Intl.DateTimeFormat('vi-VN', { timeZone, timeStyle: 'medium', hourCycle: 'h23' }).format(new Date(value))
const earlier = (origin, seconds) => typeof origin === 'number' ? origin - seconds : new Date(Date.parse(origin) - seconds * 1000)

export function SampleDetail({ sample, config, steps, targetWindows, timeZone }) {
  const localTime = value => timeLabel(value, timeZone)
  const { origin, lags } = sample
  const width = config.resolution
  return <section className="sci-fixed-detail">
    <h3>Chi tiết mẫu {localTime(origin)}</h3>
    <p>{duration(width)} mỗi Lag · {steps} Input Steps · {duration(config.input_history)} Input History</p>
    <ol className="sci-fixed-timeline" aria-label="Cửa sổ từ cũ đến mới">
      {lags.map((_, index) => {
        const lag = steps - index
        return <li key={lag}><strong>Lag {lag}</strong><span>{localTime(earlier(origin, lag * width))} – {localTime(earlier(origin, (lag - 1) * width))}</span>
          {targetWindows && <span>{number.format(lags[lag - 1])} xe/phút</span>}</li>
      })}
      <li className="sci-fixed-timeline__origin"><strong>Mốc dự báo</strong><span>{localTime(origin)}</span></li>
      {targetWindows && Object.entries(targetWindows).map(([horizon, row]) => <li key={horizon} className="sci-target-timeline">
        <strong>Target · +{duration(Number(horizon))}</strong><span>{localTime(row.start)} – {localTime(row.end)}</span>
        <span>{row.flow == null ? 'Thiếu dữ liệu' : `${number.format(row.flow)} xe/phút`}</span>
      </li>)}
    </ol>
    <div className="sci-table-wrap"><table className="sci-table">
      <thead><tr><th scope="col">Lag</th><th scope="col">Bắt đầu</th><th scope="col">Kết thúc</th><th scope="col">Lưu lượng (xe/phút)</th></tr></thead>
      <tbody>{lags.map((value, index) => <tr key={index}><th scope="row">Lag {index + 1}</th>
        <td>{localTime(earlier(origin, (index + 1) * width))}</td><td>{localTime(earlier(origin, index * width))}</td>
        <td>{number.format(value)}</td></tr>)}</tbody>
    </table></div>
  </section>
}
