import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { Database } from 'lucide-react'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { useMayflyArtifact } from '../../../hooks/useMayflyArtifact'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import { loadPreprocessingResult, preprocessingAsset } from '../utils/mayflyPreprocessing'
import '../components/MayflyAssessment.css'
import './MayflyPreprocessingPage.css'

const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const date = (iso) => iso.slice(0, 10).split('-').reverse().join('/')
const lastDay = (period) => date(new Date(Date.parse(period.end_exclusive + 'Z') - 86_400_000).toISOString())
const show = (value) => value == null ? '—' : number.format(value)

const FIGURES = [
  ['volume_before_after.png', 'Chuỗi Volume trước và sau Winsorization'],
  ['volume_distribution.png', 'Phân phối Volume trước và sau xử lý'],
  ['invalid_records.png', 'Bản ghi không hợp lệ theo detector'],
  ['quality_before_after.png', 'Số dòng thiếu phép đo trước và sau xử lý'],
]

function ResultTable({ headers, rows }) {
  return <div className="mayfly-assessment__table">
    <table>
      <thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
      <tbody>{rows.map(([id, ...cells]) => (
        <tr key={id}>{cells.map((value, index) => index === 0
          ? <th key={headers[index]} scope="row">{value}</th>
          : <td key={headers[index]}>{value}</td>)}</tr>
      ))}</tbody>
    </table>
  </div>
}

function PreprocessingResult({ result }) {
  const { config, quality, thresholds, examples } = result
  const total = (field) => quality.reduce((sum, row) => sum + row[field], 0)
  const changed = thresholds.reduce((sum, row) => sum + row.changed_count, 0)
  const fitPercentile = show(config.winsorization.quantile * 100)
  const overview = [
    ['Bản ghi nguồn', total('rows_before')],
    ['Bản ghi hợp lệ sau xử lý', total('rows_eligible')],
    ['Dòng thiếu trước → sau', `${show(total('missing_rows_before'))} → ${show(total('missing_rows_after'))}`],
    ['Dòng trùng khóa dư', total('duplicate_keys_extra_rows')],
    ['Dòng không hợp lệ phát hiện', total('invalid_rows')],
    ['Giá trị Volume đã chặn', changed],
  ]
  const qualityRows = quality.map((row) => [
    row.detector_id, row.detector_id, show(row.rows_before), show(row.rows_after),
    show(row.missing_timestamps), `${show(row.volume_missing_before)} / ${show(row.occupancy_missing_before)}`,
    `${show(row.volume_missing_after)} / ${show(row.occupancy_missing_after)}`,
    `${show(row.missing_rows_before_pct)}% → ${show(row.missing_rows_after_pct)}%`,
    show(row.invalid_rows), show(row.exact_duplicates_removed), show(row.conflicting_rows_retained),
    show(row.rows_eligible),
  ])

  return <>
    <p className="mayfly-preprocessing__intro">
      Kết quả đã tính từ dữ liệu {config.bin_seconds} giây tại {config.detectors.length} detector.
      Train: {date(config.train.start)}–{lastDay(config.train)}.
      Test: {date(config.test.start)}–{lastDay(config.test)}. Tái lập thu nhỏ ở cấp làn, không gộp làn.
    </p>
    <div className="mayfly-assessment__summary" aria-label="Kết quả tiền xử lý">
      {overview.map(([label, value]) => <div key={label}>
        <span>{label}</span><strong>{typeof value === 'number' ? show(value) : value}</strong>
      </div>)}
    </div>

    <section className="mayfly-assessment__card">
      <h2>Chất lượng trước và sau tiền xử lý</h2>
      <p>Không điền số 0. Phép đo sai được chuyển thành giá trị thiếu. Các dòng khác giá trị nhưng trùng khóa được giữ để đối chiếu và đánh dấu không hợp lệ cho cửa sổ dự báo.</p>
      <ResultTable headers={['Detector', 'Dòng trước', 'Dòng sau', 'Mốc thiếu', 'Volume / Occupancy thiếu trước', 'Volume / Occupancy thiếu sau',
        'Tỷ lệ dòng thiếu', 'Dòng lỗi', 'Trùng hoàn toàn đã bỏ', 'Dòng xung đột giữ lại', 'Dòng hợp lệ']}
      rows={qualityRows} />
    </section>

    <section className="mayfly-assessment__card">
      <h2>Winsorization</h2>
      <p><a href={config.paper} target="_blank" rel="noreferrer">Weerasekera và cộng sự (2020), mục 3.2</a> dùng ngưỡng trên {fitPercentile}%.
        Bản tái lập này tính riêng ngưỡng Volume cho từng detector từ Train rồi áp dụng cùng ngưỡng cho Test. Occupancy không bị chặn.</p>
      <ResultTable headers={['Detector', 'Tập', 'Ngưỡng (xe/30 giây)', 'Số Volume hợp lệ', 'Đã thay đổi', 'Tỷ lệ thay đổi']}
        rows={thresholds.map((row) => [
          `${row.detector_id}-${row.period}`, row.detector_id, row.period, show(row.threshold),
          show(row.valid_volume_count), show(row.changed_count),
          row.changed_pct == null ? '—' : `${show(row.changed_pct)}%`,
        ])} />
      {examples?.length > 0 && <details>
        <summary>Xem bản ghi thay đổi (tối đa hai mẫu mỗi detector và tập)</summary>
        <ResultTable headers={['Detector', 'Tập', 'Mốc (giờ địa phương)', 'Volume trước', 'Volume sau']}
          rows={examples.map((row) => [
            `${row.detector_id}-${row.timestamp}`, row.detector_id, row.period,
            `${date(row.timestamp)} ${row.timestamp.slice(11, 19)}`,
            show(row.volume_before_winsorization), show(row.volume),
          ])} />
      </details>}
    </section>

    <section className="mayfly-assessment__card">
      <h2>Biểu đồ kết quả</h2>
      <div className="mayfly-preprocessing__figures">
        {FIGURES.map(([filename, label]) => <figure key={filename}>
          <img src={preprocessingAsset(filename)} alt={label} loading="lazy" />
          <figcaption>{label}</figcaption>
        </figure>)}
      </div>
    </section>

  </>
}

const readPreprocessingSummary = (_filename, signal) => loadPreprocessingResult(signal)

export default function MayflyPreprocessingPage() {
  const { groupId } = useParams()
  const { groups, isLoading, error } = useApprovedGroups()
  const allowed = groups.some((group) => group.group_id === groupId && isMayflyAssessmentGroup(group))
  const { data: result, error: resultError, retry } = useMayflyArtifact(
    'preprocessing', allowed ? 'summary.json' : null, readPreprocessingSummary,
  )

  return <div className="sci-page sci-training-page mayfly-assessment mayfly-preprocessing">
    <ScientistBackLink to="/scientist/datasets">Tập dữ liệu đã duyệt</ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Database size={26} aria-hidden="true" /></div>
      <div className="sci-training-hero__text">
        <h1>Tiền xử lý dữ liệu</h1>
        <p>MnDOT Mayfly · I-94 Westbound</p>
      </div>
    </header>
    {allowed && <MayflyWorkflowNav />}
    {error ? <p role="alert">{error}</p>
      : isLoading ? <p role="status">Đang kiểm tra quyền truy cập…</p>
        : !allowed ? <p role="alert">Không có báo cáo tiền xử lý cho batch này hoặc bạn chưa được cấp quyền.</p>
          : resultError ? <div role="alert">{resultError}{' '}
              <button type="button" className="sci-action-chip" onClick={() => {
                retry()
              }}>Thử lại</button>
            </div>
            : result ? <PreprocessingResult result={result} /> : <p role="status">Đang tải kết quả tiền xử lý…</p>}
  </div>
}
