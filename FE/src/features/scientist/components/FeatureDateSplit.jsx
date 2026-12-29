import { ArrowLeft, CalendarDays, Scissors } from 'lucide-react'
import { useFeatureDateSplit } from '../../../hooks/useFeatureEda'
import './ValidationStudyPanel.css'
import './FeatureDateSplit.css'

const PARTITIONS = [['train', 'Train'], ['validation', 'Validation'], ['test', 'Test']]
const displayDate = (date) => date?.split('-').reverse().join('/') ?? '—'

export default function FeatureDateSplit({ api, jobId, onBack, text, number }) {
  const { data, loading, error, reload } = useFeatureDateSplit(api, jobId)
  const unassigned = data?.recordings.filter((recording) => recording.partition === 'unassigned') ?? []
  const visibleRecordings = data?.recordings.filter((recording) => recording.sample_count > 0) ?? []
  return <section className="validation-panel feature-date-split">
    <header className="validation-heading feature-date-split__hero">
      <div className="feature-date-split__title">
        <span className="feature-date-split__icon"><Scissors size={23} aria-hidden="true" /></span>
        <div><h1>Train / Validation / Test</h1>
        <p>{text('Split the saved pNEUMA lag samples by recording date.', 'Chia các mẫu lag đã tính của pNEUMA theo ngày ghi hình.')}</p></div>
      </div>
      <button type="button" className="btn-secondary feature-date-split__back" onClick={onBack}>
        <ArrowLeft size={16} aria-hidden="true" /> {text('Back to step 6', 'Quay lại bước 6')}
      </button>
    </header>
    {loading && <p role="status">{text('Loading the date split…', 'Đang tải kết quả chia theo ngày…')}</p>}
    {error && <p role="alert">{text('Could not load the date split.', 'Không tải được kết quả chia theo ngày.')}{' '}
      <button type="button" className="btn-secondary" onClick={reload}>{text('Retry', 'Thử lại')}</button></p>}
    {data && <>
      <div className="validation-partitions">
        {PARTITIONS.map(([key, label]) => {
          const recordings = data.recordings.filter((row) => row.partition === key)
          const availableDates = new Set(recordings.map((row) => row.date))
          const dates = Object.keys(data.dates).filter((date) => data.dates[date] === key)
          return <article key={key} data-partition={key}>
            <h3>{label}</h3>
            <div className="feature-date-split__stats">
              <span><strong>{number(recordings.reduce((sum, row) => sum + row.sample_count, 0))}</strong>{text('valid samples', 'mẫu hợp lệ')}</span>
              <span><strong>{number(recordings.length)}</strong>{text('recordings', 'phiên ghi')}</span>
            </div>
            <ul className="feature-date-split__dates">
              {dates.map((date) => <li key={date}><CalendarDays size={14} aria-hidden="true" />
                {displayDate(date)}{!availableDates.has(date) && text(' (no recordings)', ' (chưa có phiên)')}
              </li>)}
            </ul>
          </article>
        })}
      </div>
      {unassigned.length > 0 && <p className="validation-note">{number(unassigned.length)} {text('recordings outside the configured dates are not assigned.', 'phiên ngoài các ngày đã cấu hình không được đưa vào tập nào.')}</p>}
      <section className="feature-date-split__recordings">
        <h2>{text('Recording details', 'Chi tiết phiên ghi')}</h2>
        {visibleRecordings.length === 0 ? <p>{text('No recordings have valid samples.', 'Không có phiên nào có mẫu hợp lệ.')}</p>
          : <div className="sci-training-table-scroll sci-training-split-scroll">
        <table className="sci-training-table">
          <thead><tr>{[text('Recording date', 'Ngày ghi hình'), text('Recording', 'Phiên ghi hình'), text('Partition', 'Tập'), text('Valid samples', 'Mẫu hợp lệ')].map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
          <tbody>{visibleRecordings.map((row) => <tr key={row.session_id}>
            <td>{displayDate(row.date)}</td><td>{row.filename}</td>
            <td><span className="feature-date-split__badge" data-partition={row.partition}>
              {PARTITIONS.find(([key]) => key === row.partition)?.[1] ?? text('Unassigned', 'Chưa phân tập')}
            </span></td><td>{number(row.sample_count)}</td>
          </tr>)}</tbody>
        </table>
        </div>}
      </section>
    </>}
  </section>
}
