import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Layers3 } from 'lucide-react'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { useMayflyArtifact } from '../../../hooks/useMayflyArtifact'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import { getLagRows, readFeatureArtifact } from '../utils/mayflyFeatures'
import { clockTime, localTimestamp, readTemporalAggregation } from '../utils/mayflyTemporalAggregation'
import '../components/MayflyAssessment.css'
import './MayflyTemporalAggregationPage.css'

const labels = { '30s': '30 giây', '5min': '5 phút', '15min': '15 phút' }
const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 6 })
const dayArtifacts = new Map()
const pendingArtifacts = new Map()

function loadDayArtifact(filename, read) {
  if (dayArtifacts.has(filename)) return Promise.resolve(dayArtifacts.get(filename))
  if (!pendingArtifacts.has(filename)) {
    const request = read(filename).then((data) => {
      dayArtifacts.set(filename, data)
      if (dayArtifacts.size > 48) dayArtifacts.delete(dayArtifacts.keys().next().value)
      return data
    }).finally(() => pendingArtifacts.delete(filename))
    pendingArtifacts.set(filename, request)
  }
  return pendingArtifacts.get(filename)
}

function prepareDay(day, detector, firstDay) {
  const requests = [
    loadDayArtifact(`origins/${day}.json`, readFeatureArtifact),
    loadDayArtifact(`series/${detector}/${day}.json`, readTemporalAggregation),
  ]
  if (day > firstDay) {
    const previous = localTimestamp(day, -1).slice(0, 10)
    requests.push(loadDayArtifact(`series/${detector}/${previous}.json`, readTemporalAggregation))
  }
  return Promise.all(requests)
}

function useArtifact(filename, read = readFeatureArtifact) {
  const [response, setResponse] = useState(null)
  const cacheable = Boolean(filename && filename !== 'summary.json')
  useEffect(() => {
    if (!filename) return
    const controller = new AbortController()
    const request = cacheable ? loadDayArtifact(filename, read) : read(filename, controller.signal)
    request
      .then((data) => { if (!controller.signal.aborted) setResponse({ filename, data }) })
      .catch((error) => { if (!controller.signal.aborted) setResponse({ filename, error: error.message }) })
    return () => controller.abort()
  }, [filename, read, cacheable])
  if (cacheable && dayArtifacts.has(filename)) return { data: dayArtifacts.get(filename) }
  return filename && response?.filename === filename ? response : {}
}

function Table({ headers, rows }) {
  return <div className="mayfly-assessment__table">
    <table>
      <thead><tr>{headers.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
      <tbody>{rows.map((cells) => <tr key={cells[0]}>
        <th scope="row">{cells[0]}</th>
        {cells.slice(1).map((value, index) => <td key={headers[index + 1]}>{value}</td>)}
      </tr>)}</tbody>
    </table>
  </div>
}

function OccupancyCalculation({ day, detector, end, width, stride, current, value }) {
  const start = end - width
  const previousDay = localTimestamp(day, -stride).slice(0, 10)
  const previous = useArtifact(start < 0 ? `series/${detector}/${previousDay}.json` : null, readTemporalAggregation)
  if (previous.error) return <p role="alert">{previous.error}</p>
  if (start < 0 && !previous.data) return <p role="status">Đang tải số đo 30 giây…</p>
  const bins = Array.from({ length: width / stride }, (_, index) => {
    const binStart = start + index * stride
    const binEnd = binStart + stride
    const source = binEnd <= 0 ? previous.data : current
    const position = source.seconds_from_midnight.indexOf(binEnd <= 0 ? binEnd + 86400 : binEnd)
    const bin = source.resolutions['30s']?.[position]
    return { time: localTimestamp(day, binStart), occupancy: bin?.[2] === 1 ? bin[1] : null }
  })
  if (bins.some(bin => !Number.isFinite(bin.occupancy))) return <p>Không đủ số đo để đối chiếu.</p>
  const occupiedSeconds = bins.reduce((sum, bin) => sum + bin.occupancy * stride / 100, 0)
  return <div className="mayfly-occupancy-info">
    <strong>Cách tính Occupancy</strong>
    <div className="mayfly-occupancy-formula">
      <span>Occupancy =</span>
      <span className="mayfly-occupancy-fraction"><span>Tổng thời gian chiếm dụng</span><span>Thời gian quan sát</span></span>
      <span>× 100%</span>
    </div>
    <p className="mayfly-occupancy-result">
      {number.format(occupiedSeconds)} giây ÷ {number.format(width)} giây × 100% ≈ <strong>{number.format(value)}%</strong>
    </p>
    <p className="mayfly-occupancy-note">Thời gian chiếm dụng được suy ra từ Occupancy đã ghi ở mỗi khoảng 30 giây, không phải thời gian đo riêng của từng xe.</p>
    <ul aria-label="Số đo Occupancy theo khoảng 30 giây">
      {bins.map(bin => <li key={bin.time}>
        <time>{bin.time}</time>
        <span>{number.format(bin.occupancy)}% · {number.format(bin.occupancy * stride / 100)} giây</span>
      </li>)}
    </ul>
  </div>
}

function OccupancyValue({ lag, ...calculation }) {
  const [open, setOpen] = useState(false)
  return <div className="mayfly-occupancy-value">
    <span>{number.format(calculation.value)}</span>
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary aria-label={`Xem cách tính Occupancy của ${lag}`} title="Xem cách tính">i</summary>
      {open && <OccupancyCalculation {...calculation} />}
    </details>
  </div>
}

function LagPreview({ day, detector, origin, config, stride }) {
  const previousDay = localTimestamp(day, -stride).slice(0, 10)
  const needsPrevious = origin - (config.input_steps - 1) * config.resolution_seconds <= 0
  const current = useArtifact(`series/${detector}/${day}.json`, readTemporalAggregation)
  const previous = useArtifact(
    needsPrevious ? `series/${detector}/${previousDay}.json` : null, readTemporalAggregation,
  )
  if (current.error || previous.error) return <p role="alert">{current.error || previous.error}</p>
  if (!current.data || (needsPrevious && !previous.data)) return <p role="status">Đang tải các bước lịch sử…</p>
  const rows = getLagRows({
    day, origin, configuration: config, stride, current: current.data, previous: previous.data,
  })
  if (!rows) return <p role="alert">Không tìm thấy đủ bước lịch sử của mẫu đã chọn.</p>
  return <>
    <p>Mốc dự báo: <strong>{localTimestamp(day, origin)}</strong> · Detector {detector}</p>
    <Table headers={['Input Step', 'Bắt đầu cửa sổ', 'Kết thúc cửa sổ', `Volume (xe/${labels[config.resolution]})`, 'Occupancy (%)']}
      rows={rows.map(([lag, start, end, volume, occupancy], index) => [
        lag, start, end, number.format(volume),
        <OccupancyValue key={`${day}/${detector}/${origin}/${config.resolution}/${lag}`}
          lag={lag} day={day} detector={detector} end={origin - index * config.resolution_seconds}
          width={config.resolution_seconds} stride={stride} current={current.data} value={occupancy} />,
      ])} />
  </>
}

function OriginPicker({ day, detector, config, stride, children }) {
  const saved = useArtifact(`origins/${day}.json`)
  const [selected, setSelected] = useState(null)
  const options = saved.data?.[config.configuration] ?? []
  const origin = options.includes(selected) ? selected : (options.find((second) => second >= 28800) ?? options[0])
  return <>
    <div className="mayfly-temporal__filters">
      {children}
      <label>Thời điểm dự báo<select value={origin ?? ''} disabled={!options.length}
        onChange={(event) => setSelected(Number(event.target.value))}>
        {!options.length && <option value="">—</option>}
        {options.map((second) => <option key={second} value={second}>{clockTime(second)}</option>)}
      </select></label>
    </div>
    {saved.error ? <p role="alert">{saved.error}</p>
      : !saved.data ? <p role="status">Đang tải mốc dự báo…</p>
        : origin == null ? <p>Không có mẫu đủ {config.feature_count} đặc trưng trong ngày này.</p>
          : <LagPreview day={day} detector={detector} origin={origin} config={config} stride={stride} />}
  </>
}

function FeatureResults({ summary, groupId }) {
  const configurations = summary.configurations
  const [id, setId] = useState(configurations[0].configuration)
  const [detector, setDetector] = useState(summary.detectors[0])
  const [day, setDay] = useState(summary.first_day)
  const [changingDay, setChangingDay] = useState(false)
  const [dayError, setDayError] = useState('')
  const previousDay = localTimestamp(day, -86400).slice(0, 10)
  const nextDay = localTimestamp(day, 86400).slice(0, 10)
  const config = configurations.find((item) => item.configuration === id)
  useEffect(() => {
    for (const adjacent of [previousDay, nextDay]) {
      if (adjacent >= summary.first_day && adjacent <= summary.last_day) {
        prepareDay(adjacent, detector, summary.first_day).catch(() => {
          // A failed preload is retried if the user opens that day.
        })
      }
    }
  }, [previousDay, nextDay, detector, summary.first_day, summary.last_day])

  async function changeDay(next) {
    setChangingDay(true)
    setDayError('')
    try {
      await prepareDay(next, detector, summary.first_day)
      setDay(next)
    } catch (error) {
      setDayError(error.message)
    } finally {
      setChangingDay(false)
    }
  }
  return <>
    <section className="mayfly-assessment__card">
      <h2>Cấu hình thực nghiệm</h2>
      <Table headers={['Configuration', 'Input Resolution', 'Input Steps', 'Input History', 'Number of Features']}
        rows={configurations.map((item) => [item.configuration, labels[item.resolution],
          item.input_steps, `${item.input_history_minutes} phút`, item.feature_count])} />
    </section>
    <section className="mayfly-assessment__card">
      <h2>Dữ liệu đặc trưng</h2>
      <OriginPicker day={day} detector={detector} config={config} stride={summary.stride_seconds}>
        <label>Cấu hình<select value={id} onChange={(event) => setId(event.target.value)}>
          {configurations.map((item) => <option key={item.configuration}>{item.configuration}</option>)}
        </select></label>
        <label>Detector<select value={detector} disabled={changingDay} onChange={(event) => setDetector(event.target.value)}>
          {summary.detectors.map((name) => <option key={name}>{name}</option>)}
        </select></label>
      </OriginPicker>
      <nav className="mayfly-feature-days" aria-label="Chuyển ngày dữ liệu đặc trưng">
        <button type="button" className="sci-action-chip" disabled={changingDay || day === summary.first_day}
          onClick={() => changeDay(previousDay)}>‹ Ngày trước</button>
        <time dateTime={day} aria-live="polite">{day.split('-').reverse().join('/')}</time>
        <button type="button" className="sci-action-chip" disabled={changingDay || day === summary.last_day}
          onClick={() => changeDay(nextDay)}>Ngày sau ›</button>
      </nav>
      {dayError && <p role="alert">{dayError}</p>}
    </section>
    <section className="mayfly-assessment__card">
      <h2>Kết quả xây dựng đặc trưng</h2>
      <Table headers={['Configuration', 'Mẫu hợp lệ', 'Số đặc trưng']}
        rows={configurations.map((item) => [
          item.configuration, number.format(item.valid_samples), item.feature_count,
        ])} />
    </section>
    <div className="mayfly-temporal__pagination">
      <Link className="sci-training-button" to={`/scientist/datasets/groups/${groupId}/mayfly-target-construction`}>Xây dựng Target</Link>
    </div>
  </>
}

export default function MayflySpatiotemporalFeaturesPage() {
  const { groupId } = useParams()
  const { groups, isLoading, error } = useApprovedGroups()
  const allowed = groups.some((group) => group.group_id === groupId && isMayflyAssessmentGroup(group))
  const summary = useMayflyArtifact('features', allowed ? 'summary.json' : null, readFeatureArtifact)
  return <div className="sci-page sci-training-page mayfly-assessment mayfly-temporal">
    <ScientistBackLink to={`/scientist/datasets/groups/${groupId}/mayfly-temporal-aggregation`}>
      Tổng hợp dữ liệu theo thời gian
    </ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Layers3 size={26} aria-hidden="true" /></div>
      <div className="sci-training-hero__text"><h1>Xây dựng đặc trưng không gian và thời gian</h1><p>MnDOT Mayfly · I-94 Westbound</p></div>
    </header>
    {allowed && <MayflyWorkflowNav />}
    {error ? <p role="alert">{error}</p>
      : isLoading ? <p role="status">Đang kiểm tra quyền truy cập…</p>
        : !allowed ? <p role="alert">Batch này không có dữ liệu đặc trưng Mayfly hoặc bạn chưa được cấp quyền.</p>
          : summary.error ? <p role="alert">{summary.error}</p>
            : summary.data ? <FeatureResults summary={summary.data} groupId={groupId} /> : <p role="status">Đang tải kết quả…</p>}
  </div>
}
