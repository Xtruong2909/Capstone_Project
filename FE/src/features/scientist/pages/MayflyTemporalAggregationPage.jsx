import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowRight, Clock3, SlidersHorizontal } from 'lucide-react'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { useMayflyArtifact } from '../../../hooks/useMayflyArtifact'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import {
  localTimestamp, readTemporalAggregation, secondsFromClock,
} from '../utils/mayflyTemporalAggregation'
import '../components/MayflyAssessment.css'
import './MayflyTemporalAggregationPage.css'

const RESOLUTIONS = {
  '30s': '30 giây',
  '5min': '5 phút',
  '15min': '15 phút',
}
const FORMATS = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 4 })
const format = (value) => value == null ? '—' : FORMATS.format(value)
const PAGE_SIZES = [10, 20, 30, 50, 100, 200]

function useArtifact(filename) {
  return useMayflyArtifact('aggregation', filename, readTemporalAggregation)
}

function Table({ headers, rows }) {
  return <div className="mayfly-assessment__table">
    <table>
      <thead><tr>{headers.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
      <tbody>{rows.map(([key, ...cells]) => <tr key={key}>
        {cells.map((value, i) => <td key={headers[i]}>{value}</td>)}
      </tr>)}</tbody>
    </table>
  </div>
}

function QualitySummary({ result }) {
  return <section className="mayfly-assessment__card">
    <h2>Số bản ghi theo độ phân giải</h2>
    <div className="mayfly-aggregation__stats">
      {Object.entries(RESOLUTIONS).map(([id, label]) => {
        const row = result.totals.find((item) => item.resolution === id)
        return <article className="mayfly-aggregation__stat" key={id}>
          <h3>{label}</h3>
          <strong>{format(row?.windows)}</strong><span> Tổng bản ghi</span>
          <dl><div><dt>Hợp lệ</dt><dd>{format(row?.valid_windows)}</dd></div>
            <div><dt>Không hợp lệ</dt><dd>{format(row?.invalid_windows)}</dd></div></dl>
        </article>
      })}
    </div>
  </section>
}

function AggregatedData({ config }) {
  const [detector, setDetector] = useState(config.detectors[0])
  const [day, setDay] = useState(config.first_day)
  const [from, setFrom] = useState('08:00:00')
  const [to, setTo] = useState('09:00:00')
  const [resolution, setResolution] = useState('5min')
  const [page, setPage] = useState(0)
  const [pageSize, setPageSize] = useState(30)
  const view = useArtifact(`series/${detector}/${day}.json`)
  const fromSecond = secondsFromClock(from, 0)
  const toSecond = secondsFromClock(to, 86400)
  const windowSeconds = config.resolutions[resolution] * config.stride_seconds
  const records = (view.data?.seconds_from_midnight ?? []).flatMap((second, index) => {
    if (second < fromSecond || second > toSecond) return []
    const [volume, , count] = view.data.resolutions[resolution][index]
    if (count == null) return []
    const start = localTimestamp(day, second - windowSeconds)
    const end = localTimestamp(day, second)
    const interval = start.slice(0, 10) === end.slice(0, 10)
      ? `${start.slice(11)} – ${end.slice(11)}`
      : `${start} – ${end}`
    return [[second, end, interval, format(volume)]]
  })
  const pageCount = Math.ceil(records.length / pageSize)
  const firstRow = page * pageSize
  const lastRow = Math.min(firstRow + pageSize, records.length)
  const updateFilter = (setter) => (event) => {
    setter(event.target.value)
    setPage(0)
  }

  return <section className="mayfly-assessment__card">
    <div className="mayfly-aggregation__heading">
      <h2>Dữ liệu sau tổng hợp</h2>
      <div className="mayfly-aggregation__segments" role="group" aria-label="Độ phân giải">
        {Object.entries(RESOLUTIONS).map(([id, label]) => <button key={id} type="button"
          aria-pressed={resolution === id} onClick={() => { setResolution(id); setPage(0) }}>{label}</button>)}
      </div>
    </div>
    <div className="mayfly-aggregation__toolbar">
    <div className="mayfly-aggregation__filter-title"><SlidersHorizontal size={16} aria-hidden="true" /> Bộ lọc</div>
    <div className="mayfly-temporal__filters">
      <label>Detector<select value={detector} onChange={updateFilter(setDetector)}>
        {config.detectors.map((id) => <option key={id}>{id}</option>)}
      </select></label>
      <label>Ngày<input type="date" value={day} min={config.first_day} max={config.last_day}
        onChange={(event) => {
          const next = event.target.value
          if (next >= config.first_day && next <= config.last_day) {
            setDay(next)
            setPage(0)
          }
        }} /></label>
      <label>Từ giờ<input type="time" step="30" value={from} onChange={updateFilter(setFrom)} /></label>
      <label>Đến giờ<input type="time" step="30" value={to} onChange={updateFilter(setTo)} /></label>
      <button type="button" className="sci-action-chip" onClick={() => {
        setFrom('')
        setTo('')
        setPage(0)
      }}>Cả ngày</button>
      <label>Số dòng mỗi trang<select value={pageSize} onChange={(event) => {
        setPageSize(Number(event.target.value))
        setPage(0)
      }}>
        {PAGE_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
      </select></label>
    </div>
    <p>Lọc theo thời điểm kết thúc cửa sổ (giờ địa phương).</p>
    </div>
    {fromSecond > toSecond ? <p role="alert">Giờ bắt đầu phải trước hoặc bằng giờ kết thúc.</p>
      : view.error ? <p role="alert">{view.error} <button type="button" onClick={view.retry}>Thử lại</button></p>
        : !view.data ? <p role="status">Đang tải dữ liệu tổng hợp…</p>
          : records.length === 0 ? <p>Không có bản ghi trong khoảng đã chọn.</p>
            : <>
              <Table headers={['Kết thúc cửa sổ', 'Khoảng thời gian tổng hợp', `Volume (xe/${RESOLUTIONS[resolution]})`]}
                rows={records.slice(firstRow, lastRow)} />
              <div className="mayfly-temporal__pagination">
                <span>{format(firstRow + 1)}–{format(lastRow)} / {format(records.length)} bản ghi</span>
                {pageCount > 1 && <>
                  <button type="button" className="sci-action-chip" disabled={page === 0} onClick={() => setPage(page - 1)}>Trước</button>
                  <span>{page + 1} / {pageCount}</span>
                  <button type="button" className="sci-action-chip" disabled={page + 1 >= pageCount} onClick={() => setPage(page + 1)}>Sau</button>
                </>}
              </div>
            </>}
  </section>
}

function Results({ result, groupId }) {
  return <>
    <QualitySummary result={result} />
    <AggregatedData config={result.config} />
    <div className="mayfly-temporal__pagination">
      <Link className="sci-training-button" to={`/scientist/datasets/groups/${groupId}/mayfly-spatiotemporal-features`}>
        Xây dựng đặc trưng <ArrowRight size={16} aria-hidden="true" />
      </Link>
    </div>
  </>
}

export default function MayflyTemporalAggregationPage() {
  const { groupId } = useParams()
  const { groups, isLoading, error } = useApprovedGroups()
  const allowed = groups.some((group) => group.group_id === groupId && isMayflyAssessmentGroup(group))
  const snapshot = useArtifact(allowed ? 'summary.json' : null)
  return <div className="sci-page sci-training-page mayfly-assessment mayfly-temporal mayfly-aggregation">
    <ScientistBackLink to="/scientist/datasets">Tập dữ liệu đã duyệt</ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Clock3 size={26} aria-hidden="true" /></div>
      <div className="sci-training-hero__text"><h1>Tổng hợp dữ liệu theo thời gian</h1><p>MnDOT Mayfly · I-94 Westbound</p></div>
    </header>
    {allowed && <MayflyWorkflowNav />}
    {error ? <p role="alert">{error}</p>
      : isLoading ? <p role="status">Đang kiểm tra quyền truy cập…</p>
        : !allowed ? <p role="alert">Batch này không có báo cáo tổng hợp Mayfly hoặc bạn chưa được cấp quyền.</p>
          : snapshot.error ? <p role="alert">{snapshot.error} <button type="button" onClick={snapshot.retry}>Thử lại</button></p>
            : snapshot.data ? <Results result={snapshot.data} groupId={groupId} /> : <p role="status">Đang tải báo cáo tổng hợp…</p>}
  </div>
}
