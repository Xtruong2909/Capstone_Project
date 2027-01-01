import { Database } from 'lucide-react'
import ScientistBackLink from './ScientistBackLink'
import assessment from '../data/mayflyAssessment.json'
import './MayflyAssessment.css'

const format = new Intl.NumberFormat('vi-VN')
const percent = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const total = (field) => assessment.detectors.reduce((sum, detector) => sum + detector[field], 0)

export default function MayflyAssessment({ groupName }) {
  const rows = total('rows')
  const usable = total('valid')
  const stations = assessment.detectors.length
  const start = assessment.start.slice(0, 10).split('-').reverse().join('/')
  const end = assessment.end.slice(0, 10).split('-').reverse().join('/')

  return (
    <div className="sci-page sci-training-page mayfly-assessment">
      <ScientistBackLink to="/scientist/datasets">Tập dữ liệu đã duyệt</ScientistBackLink>
      <header className="sci-training-hero">
        <div className="sci-training-hero__icon"><Database size={26} aria-hidden="true" /></div>
        <div className="sci-training-hero__text">
          <h1>Tìm hiểu và đánh giá chất lượng dữ liệu</h1>
          <p>{groupName} · {start}–{end} · Mỗi {assessment.intervalSeconds} giây</p>
        </div>
      </header>

      <section className="mayfly-assessment__summary" aria-label="Phạm vi dữ liệu đã kiểm tra">
        <div><span>Bản ghi đã đối chiếu</span><strong>{format.format(rows)}</strong></div>
        <div><span>Bản ghi hợp lệ</span><strong>{format.format(usable)}</strong></div>
        <div><span>Detector · Station quan sát</span><strong>{stations} · {stations}</strong></div>
        <div><span>Nguồn đã kiểm tra</span><strong>{assessment.csvFiles} CSV · {assessment.rawFiles} JSON</strong></div>
      </section>

      <section className="mayfly-assessment__card" aria-labelledby="mayfly-quality">
        <h2 id="mayfly-quality">Chất lượng theo detector</h2>
        <p>CSV đã đối chiếu với JSON gốc. Mốc thiếu: {total('missingBins')}; dòng trùng khóa: {total('duplicates')}. Có {format.format(rows - usable)} dòng không hợp lệ: {total('missing')} dòng có số đo thiếu và {total('invalid')} dòng vi phạm miền giá trị. Tỷ lệ hợp lệ: {percent.format(100 * usable / rows)}%.</p>
        <div className="mayfly-assessment__table">
          <table>
            <thead><tr><th scope="col">Station</th><th scope="col">Detector</th><th scope="col">Vị trí</th><th scope="col">Làn quan sát / cấu hình</th><th scope="col">Dòng thiếu phép đo</th><th scope="col">Dòng lỗi miền</th><th scope="col">Hợp lệ</th></tr></thead>
            <tbody>{assessment.detectors.map((item) => (
              <tr key={item.detector}><th scope="row">{item.station}</th><td>{item.detector}</td><td>{item.location}</td><td>{item.observedLanes} / {item.configuredLanes}</td><td>{item.missing}</td><td>{item.invalid}</td><td>{percent.format(100 * item.valid / item.rows)}%</td></tr>
            ))}</tbody>
          </table>
        </div>
        <p>Volume là số xe mỗi 30 giây. Occupancy là phần trăm thời gian cảm biến bị chiếm dụng trong khoảng đo.</p>
      </section>
    </div>
  )
}
