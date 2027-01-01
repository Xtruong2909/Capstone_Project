import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ChevronLeft, ChevronRight, Crosshair, SlidersHorizontal } from 'lucide-react'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { useMayflyArtifact } from '../../../hooks/useMayflyArtifact'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import { secondsFromClock } from '../utils/mayflyTemporalAggregation'
import { readTargetArtifact, targetTableRows } from '../utils/mayflyTargets'
import '../components/MayflyAssessment.css'
import './MayflyTemporalAggregationPage.css'

const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 6 })
const PAGE_SIZE = 30

function useTargetArtifact(filename) {
  return useMayflyArtifact('target', filename, readTargetArtifact)
}

function Table({ headers, rows }) {
  return <div className="mayfly-assessment__table">
    <table>
      <thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
      <tbody>{rows.map(([key, ...cells]) => <tr key={key}>
        {cells.map((value, index) => <td key={headers[index]}>{value}</td>)}
      </tr>)}</tbody>
    </table>
  </div>
}

function LoadError({ error, retry }) {
  return <p role="alert">{error}{' '}
    <button type="button" className="sci-action-chip" onClick={retry}>Thử lại</button>
  </p>
}

function TargetPreview({ detector, config, results }) {
  const [id, setId] = useState(results[0].configuration)
  const [day, setDay] = useState(config.first_day)
  const [from, setFrom] = useState('08:00:00')
  const [to, setTo] = useState('09:00:00')
  const [page, setPage] = useState(0)
  const update = (setter) => (event) => {
    setter(event.target.value)
    setPage(0)
  }
  const result = results.find((row) => row.configuration === id)
  const series = useTargetArtifact(`series/${detector}/${day}.json`)
  const reversed = secondsFromClock(from, 0) > secondsFromClock(to, 86399)
  const rows = series.data && result ? targetTableRows({
    series: series.data, day, from, to, result, horizonSeconds: config.output_minutes * 60,
  }) : []
  const pageCount = Math.ceil(rows.length / PAGE_SIZE)
  const firstRow = page * PAGE_SIZE
  const lastRow = Math.min(firstRow + PAGE_SIZE, rows.length)
  return <section className="mayfly-assessment__card mayfly-aggregation mayfly-target-preview">
    <div className="mayfly-aggregation__heading">
      <h2>Dữ liệu Target</h2>
      <span className="mayfly-target-preview__detector">Detector {detector}</span>
    </div>
    <div className="mayfly-aggregation__toolbar">
      <div className="mayfly-aggregation__filter-title"><SlidersHorizontal size={16} aria-hidden="true" /> Bộ lọc</div>
      <div className="mayfly-temporal__filters">
      <label>Cấu hình<select value={id} onChange={update(setId)}>
        {results.map((row) => <option key={row.configuration}>{row.configuration}</option>)}
      </select></label>
      <label>Ngày<input type="date" value={day} min={config.first_day} max={config.last_day}
        onChange={(event) => {
          const next = event.target.value
          if (next >= config.first_day && next <= config.last_day) {
            setDay(next)
            setPage(0)
          }
        }} /></label>
      <label>Từ giờ<input type="time" step="30" value={from} onChange={update(setFrom)} /></label>
      <label>Đến giờ<input type="time" step="30" value={to} onChange={update(setTo)} /></label>
      <button type="button" className="sci-action-chip" onClick={() => {
        setFrom('')
        setTo('')
        setPage(0)
      }} aria-pressed={!from && !to}>Cả ngày</button>
      </div>
      <p>Lọc theo mốc dự báo. Mỗi Target là tổng số xe trong {config.output_minutes} phút tiếp theo.</p>
    </div>
    {reversed ? <p role="alert">Giờ bắt đầu phải trước hoặc bằng giờ kết thúc.</p>
      : series.error ? <LoadError error={series.error} retry={series.retry} />
        : !series.data ? <p role="status">Đang tải dữ liệu Target…</p>
          : rows.length === 0 ? <p>Không có mẫu hợp lệ trong khoảng này.</p>
            : <>
              <Table headers={['Mốc dự báo', 'Bắt đầu khoảng Target', 'Kết thúc khoảng Target', `Lưu lượng Target (xe/${config.output_minutes} phút)`]}
                rows={rows.slice(firstRow, lastRow).map((cells) => [cells[0], ...cells.slice(0, 3), number.format(cells[3])])} />
              <div className="mayfly-temporal__pagination mayfly-target-preview__pager">
                <span>{number.format(firstRow + 1)}–{number.format(lastRow)} / {number.format(rows.length)} mẫu</span>
                {pageCount > 1 && <>
                  <nav aria-label="Phân trang dữ liệu Target">
                    <button type="button" className="sci-action-chip" disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={14} aria-hidden="true" /> Trước</button>
                    <span>Trang {page + 1} / {pageCount}</span>
                    <button type="button" className="sci-action-chip" disabled={page + 1 >= pageCount} onClick={() => setPage(page + 1)}>Sau <ChevronRight size={14} aria-hidden="true" /></button>
                  </nav>
                </>}
              </div>
            </>}
  </section>
}

function TargetResults({ summary, groupId, requestedDetector }) {
  const { config } = summary
  const [detector, setDetector] = useState(
    config.input_detectors.includes(requestedDetector) ? requestedDetector : config.default_target_detector,
  )
  const results = summary.results.filter((row) => row.target_detector === detector)
  return <>
    <section className="mayfly-assessment__card">
      <h2>Cấu hình Target</h2>
      <p>Thượng lưu → hạ lưu (IRIS {config.spatial_snapshot.slice(0, 10)}):{' '}
        {config.spatial_order.map((position) => position.detector_id).join(' → ')}.
        {' '}{config.default_target_detector} là vị trí giữa của cấu hình MnDOT thu nhỏ.</p>
      <div className="mayfly-temporal__filters">
        <label>Detector mục tiêu<select value={detector} onChange={(event) => setDetector(event.target.value)}>
          {config.spatial_order.map((position) => <option key={position.detector_id} value={position.detector_id}>
            {position.detector_id} · {position.cross_section}
          </option>)}
        </select></label>
      </div>
      <Table headers={['Thành phần', 'Giá trị']} rows={[
        ['variable', 'Target Variable', config.target_variable],
        ['detector', 'Target Detector', detector],
        ['horizon', 'Output Aggregation', `${config.output_minutes} phút`],
        ['stride', 'Stride', `${config.stride_seconds} giây`],
        ['features', 'Input Features', config.input_features],
      ]} />
    </section>
    <TargetPreview key={detector} detector={detector} config={config} results={results} />
    <section className="mayfly-assessment__card">
      <h2>Kết quả xây dựng dataset</h2>
      <Table headers={['Configuration', 'Input Features', 'Target', 'Số mẫu hợp lệ']}
        rows={results.map((row) => [
          row.configuration, row.configuration, row.input_features, row.target, number.format(row.valid_samples),
        ])} />
    </section>
    <div className="mayfly-temporal__pagination">
      <Link className="sci-training-button" to={`/scientist/datasets/groups/${groupId}/mayfly-train-test?detector=${detector}`}>
        Chia dữ liệu huấn luyện và kiểm thử
      </Link>
    </div>
  </>
}

export default function MayflyTargetConstructionPage() {
  const { groupId } = useParams()
  const [params] = useSearchParams()
  const { groups, isLoading, error } = useApprovedGroups()
  const allowed = groups.some((group) => group.group_id === groupId && isMayflyAssessmentGroup(group))
  const summary = useTargetArtifact(allowed ? 'summary.json' : null)
  return <div className="sci-page sci-training-page mayfly-assessment mayfly-temporal">
    <ScientistBackLink to={`/scientist/datasets/groups/${groupId}/mayfly-spatiotemporal-features`}>
      Xây dựng đặc trưng
    </ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Crosshair size={26} aria-hidden="true" /></div>
      <div className="sci-training-hero__text"><h1>Xây dựng giá trị cần dự báo</h1><p>MnDOT Mayfly · I-94 Westbound</p></div>
    </header>
    {allowed && <MayflyWorkflowNav />}
    {error ? <p role="alert">{error}</p>
      : isLoading ? <p role="status">Đang kiểm tra quyền truy cập…</p>
        : !allowed ? <p role="alert">Batch này không có dữ liệu Target Mayfly hoặc bạn chưa được cấp quyền.</p>
          : summary.error ? <LoadError error={summary.error} retry={summary.retry} />
            : summary.data ? <TargetResults summary={summary.data} groupId={groupId} requestedDetector={params.get('detector')} />
              : <p role="status">Đang tải kết quả…</p>}
  </div>
}
