import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, BarChart3, Play } from 'lucide-react'
import { useLanguage } from '../../../hooks/useLanguage'
import { useScientistEda } from '../../../hooks/useScientistEda'
import { useGroupDatasets } from '../../../hooks/useScientistData'
import { formatBytes } from '../utils/formatters'
import ScientistUnivariatePanel from './ScientistUnivariatePanel'
import ScientistQualityPanel from './ScientistQualityPanel'
import ScientistOutlierPanel from './ScientistOutlierPanel'
import ScientistRelationshipPanel from './ScientistRelationshipPanel'
import ScientistFeaturePanel from './ScientistFeaturePanel'
import EdaMethods from '../components/EdaMethods'
import './ScientistEdaPage.css'

const tabs = [
  ['Understanding the Data', 'Hiểu dữ liệu'],
  ['Univariate Analysis', 'Phân tích từng biến'],
  ['Bivariate & Multivariate Analysis', 'Phân tích mối quan hệ giữa các biến'],
  ['Missing Value Analysis', 'Phân tích dữ liệu thiếu'],
  ['Outlier Detection', 'Phát hiện ngoại lệ'],
  ['Traffic Feature Engineering', 'Xây dựng đặc trưng giao thông'],
]
const terms = {
  'Korean local time': 'Giờ địa phương Hàn Quốc', 'Drone ID': 'Mã drone',
  'Orthophoto X': 'Tọa độ X trên ảnh trực giao', 'Orthophoto Y': 'Tọa độ Y trên ảnh trực giao',
  'Projected X': 'Tọa độ phẳng X', 'Projected Y': 'Tọa độ phẳng Y',
  'Vehicle length': 'Chiều dài xe', 'Vehicle width': 'Chiều rộng xe',
  'Acceleration derived from speed': 'Gia tốc tính từ vận tốc', 'Road section ID': 'Mã đoạn đường',
  'Lane number': 'Số làn', 'Full visibility flag': 'Cờ quan sát đầy đủ',
  Time: 'Thời gian', Identifier: 'Định danh', 'Vehicle Category': 'Loại phương tiện',
  Position: 'Vị trí', Dimension: 'Kích thước', Rotation: 'Góc quay', Velocity: 'Vận tốc',
  Acceleration: 'Gia tốc', 'Data Quality': 'Chất lượng dữ liệu', Other: 'Khác',
  float: 'Số thập phân', integer: 'Số nguyên', string: 'Văn bản', unknown: 'Chưa xác định',
  boolean: 'Cờ', mixed: 'Hỗn hợp', 'Track ID': 'Mã quỹ đạo', 'Vehicle class': 'Loại phương tiện',
  'Vehicle class code': 'Mã loại phương tiện', 'Relative time': 'Thời gian tương đối',
  'Track travel distance': 'Quãng đường của quỹ đạo', 'Track average speed': 'Vận tốc trung bình của quỹ đạo',
  Latitude: 'Vĩ độ', Longitude: 'Kinh độ', Speed: 'Tốc độ',
  'Longitudinal acceleration': 'Gia tốc dọc', 'Lateral acceleration': 'Gia tốc ngang',
  'Source position': 'Vị trí trong hệ nguồn', 'Object dimension': 'Kích thước đối tượng',
  'Rotation vector component': 'Thành phần vector xoay', 'Velocity component': 'Thành phần vận tốc',
  'No unit': 'Không có đơn vị',
  'Acceleration component': 'Thành phần gia tốc', 'Interpolated observation': 'Bản ghi nội suy',
  Unknown: 'Chưa xác định', Continuous: 'Liên tục', 'Gap detected': 'Phát hiện khoảng trống',
  Overlapping: 'Chồng lấn',
  'Frame index': 'Chỉ số khung hình', frame: 'Khung hình', 'Lane ID': 'Mã làn đường',
  'Frenet position s': 'Vị trí dọc đường tham chiếu (s)', 'Frenet position d': 'Độ lệch ngang (d)',
  'Frenet velocity s': 'Vận tốc theo trục Frenet s', 'Frenet velocity d': 'Vận tốc theo trục Frenet d',
  'Frenet acceleration s': 'Gia tốc theo trục Frenet s', 'Frenet acceleration d': 'Gia tốc theo trục Frenet d',
  'Image X': 'Tọa độ X trên ảnh', 'Image Y': 'Tọa độ Y trên ảnh',
  'Ground X': 'Tọa độ mặt đất X', 'Ground Y': 'Tọa độ mặt đất Y',
  'Vehicle corners in image': 'Các góc xe trên ảnh', 'Vehicle corners on ground': 'Các góc xe trên mặt đất',
  'Imputed observation': 'Bản ghi có giá trị được điền',
  'Local X offset': 'Độ lệch tọa độ X so với điểm tham chiếu',
  'Local Y offset': 'Độ lệch tọa độ Y so với điểm tham chiếu',
  'Bounding box length': 'Chiều dài khung bao',
  'Bounding box width': 'Chiều rộng khung bao',
  'Global X velocity': 'Vận tốc theo trục X toàn cục',
  'Global Y velocity': 'Vận tốc theo trục Y toàn cục',
  'UTM easting': 'Tọa độ X trong hệ UTM 32N',
  'UTM northing': 'Tọa độ Y trong hệ UTM 32N',
  'Road user orientation': 'Góc hướng của đối tượng giao thông',
}

// Official TUMDOT-ING data dictionary, also applied to previously saved EDA results.
const INGOLSTADT_NOMINAL_HZ = 30
const INGOLSTADT_COLUMNS = {
  timestep: ['Relative time', 's', 'Time'],
  track_id: ['Track ID', 'No unit', 'Identifier'],
  category: ['Vehicle class', 'No unit', 'Vehicle Category'],
  x_local: ['Local X offset', 'm', 'Position'],
  y_local: ['Local Y offset', 'm', 'Position'],
  length: ['Bounding box length', 'm', 'Dimension'],
  width: ['Bounding box width', 'm', 'Dimension'],
  vel_x_glob: ['Global X velocity', 'm/s', 'Velocity'],
  vel_y_glob: ['Global Y velocity', 'm/s', 'Velocity'],
  abs_velocity: ['Speed', 'm/s', 'Velocity'],
  x_glob_utm32n: ['UTM easting', 'm', 'Position'],
  y_glob_utm32n: ['UTM northing', 'm', 'Position'],
  rotation: ['Road user orientation', 'rad', 'Rotation'],
}

function Table({ headers, rows }) {
  return <div className="sci-table-wrap"><table className="sci-table">
    <thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
    <tbody>{rows.map(([key, ...cells]) => <tr key={key}>
      {cells.map((cell, index) => <td key={headers[index]}>{cell}</td>)}
    </tr>)}</tbody>
  </table></div>
}

function FeatureFeasibility({ sessions, text, yingtian }) {
  const withinFile = (check) => sessions.some((session) => {
    const known = session.columns.filter(({ meaning, valid }) => meaning && valid > 0)
    return check(session, (meaning) => known.some((column) => column.meaning === meaning))
  })
  const time = withinFile((session) => session.time?.distinct_timestamps > 0)
  const spatialTracks = withinFile((session) =>
    session.time?.distinct_timestamps > 1 && session.track_count > 0 && session.axis_labels.length >= 2 &&
    session.axis_labels.every((axis) => Object.hasOwn(session.bounds, axis)))
  const speed = withinFile((session, has) => has('Speed') || has('Track average speed') ||
    (yingtian && has('Frenet velocity s') && has('Frenet velocity d')) || hasMeasuredAxes(session, 'Velocity', 'm/s'))
  const acceleration = withinFile((session, has) => has('Acceleration derived from speed') ||
    (has('Longitudinal acceleration') && has('Lateral acceleration')) ||
    (yingtian && has('Frenet acceleration s') && has('Frenet acceleration d')) || hasMeasuredAxes(session, 'Acceleration', 'm/s²'))
  const composition = withinFile((session) => session.track_count > 0 && session.category_count > 0)
  const absolute = withinFile((session) => Boolean(session.time?.absolute_start))
  const statuses = [
    text('Extractable', 'Có thể trích xuất'),
    text('Configuration required', 'Cần bổ sung cấu hình'),
    text('Insufficient data', 'Không đủ dữ liệu'),
    text('Undetermined', 'Chưa xác định'),
  ]
  const anyMetadata = sessions.some((session) => session.columns.some(({ meaning }) => meaning))
  const missing = anyMetadata ? 2 : 3
  const rows = [
    [text('Traffic flow', 'Lưu lượng giao thông'), text('Track ID, time, coordinates', 'Mã quỹ đạo, thời gian, tọa độ'), yingtian ? text('vehicles/min', 'xe/phút') : text('vehicles/h', 'xe/giờ'), spatialTracks ? 1 : missing, text('Define an A–B counting line; count crossings by time window.', 'Xác định đường đếm A–B; đếm lượt cắt đường theo cửa sổ thời gian.')],
    [text('Vehicles in a region', 'Số lượng phương tiện trong vùng'), text('Track ID, time, coordinates', 'Mã quỹ đạo, thời gian, tọa độ'), text('vehicles', 'xe'), spatialTracks ? 1 : missing, text('Define a region and count unique IDs within each window.', 'Xác định vùng và đếm mã phân biệt trong từng cửa sổ.')],
    [text('Average speed', 'Vận tốc trung bình'), text('Speed or velocity components', 'Tốc độ hoặc các thành phần vận tốc'), 'm/s', speed ? 0 : missing, text('Use speed or horizontal vector magnitude; convert units before averaging.', 'Dùng tốc độ hoặc độ lớn vector ngang; đổi đơn vị trước khi lấy trung bình.')],
    [text('Traffic density', 'Mật độ giao thông'), text('Track ID, time, coordinates', 'Mã quỹ đạo, thời gian, tọa độ'), text('vehicles/km', 'xe/km'), spatialTracks ? 1 : missing, text('Define segment boundaries and length; normalize the vehicle count by distance.', 'Xác định ranh giới và chiều dài đoạn đường; chia số xe cho chiều dài.')],
    [text('Average acceleration', 'Gia tốc trung bình'), text('Acceleration or its components', 'Gia tốc hoặc các thành phần gia tốc'), 'm/s²', acceleration ? 0 : missing, text('Average the supplied acceleration or the horizontal vector magnitude over a time window.', 'Lấy trung bình gia tốc có sẵn hoặc độ lớn vector gia tốc ngang theo cửa sổ thời gian.')],
    [text('Vehicle composition', 'Thành phần phương tiện'), text('Track ID, vehicle category', 'Mã quỹ đạo, loại phương tiện'), '%', composition ? 0 : missing, text('Compute shares from distinct IDs by category within a file or session.', 'Tính tỷ trọng từ mã phân biệt theo loại trong từng tệp hoặc phiên.')],
    [text('Time features', 'Đặc trưng thời gian'), text('Timestamp and time origin', 'Timestamp và mốc thời gian'), text('s or category', 's hoặc nhóm'), time ? 0 : missing,
      absolute ? text('Use elapsed time or derive calendar features in a specified timezone.', 'Dùng thời gian trôi qua hoặc tạo đặc trưng lịch theo múi giờ xác định.')
        : text('Only relative features; hour of day and weekday require an absolute time origin.', 'Chỉ tạo đặc trưng tương đối; giờ trong ngày và thứ cần mốc thời gian tuyệt đối.')],
  ]
  return <Table headers={[
    text('Feature', 'Đặc trưng'), text('Required columns', 'Cột dữ liệu cần thiết'),
    text('Output unit', 'Đơn vị đầu ra'), text('Status', 'Trạng thái'), text('Condition or method', 'Điều kiện hoặc phương pháp'),
  ]} rows={rows.map(([name, columns, unit, status, method]) => [
    name, name, columns, unit, <span className="sci-eda__badge" data-status={status}>{statuses[status]}</span>, method,
  ])} />
}

function hasMeasuredAxes(session, group, unit) {
  return ['x', 'y'].every((axis) => session.columns.some((column) =>
    column.group === group && column.unit === unit && column.valid > 0 &&
    column.name.toLowerCase().endsWith(`_${axis}`)))
}

function Result({ job, text, term, number, unknown, organization, locale, yingtian, ingolstadt }) {
  const [page, setPage] = useState(0)
  const [showAllColumns, setShowAllColumns] = useState(false)
  const result = job.result
  const observationCounts = result.sessions.map((session) => session.observations)
  const firstTimeSpan = result.sessions.find(({ time }) => Number.isFinite(time?.minimum) && Number.isFinite(time.maximum)
    && Number.isFinite(time.duration_seconds))
  const columnLimit = 8
  const visibleColumns = showAllColumns ? result.columns : result.columns.slice(0, columnLimit)
  const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })
  const sessions = [...result.sessions].sort((left, right) => {
    const a = Date.parse(left.time?.absolute_start)
    const b = Date.parse(right.time?.absolute_start)
    if (Number.isFinite(a) && Number.isFinite(b) && a !== b) return a - b
    if (Number.isFinite(a) !== Number.isFinite(b)) return Number.isFinite(a) ? -1 : 1
    return collator.compare(left.filename, right.filename)
  })
  const measured = (value, unit) => value == null ? unknown : `${number(value)} ${unit}`
  const steps = sessions.map(({ time }) => time?.step_seconds).filter((value) => value > 0).sort((a, b) => a - b)
  const middle = Math.floor(steps.length / 2)
  const typicalStep = steps.length ? (steps[middle] + steps[Math.floor((steps.length - 1) / 2)]) / 2 : null
  const durations = sessions.map(({ time }) => time?.duration_seconds)
  const duration = durations.every(Number.isFinite) ? durations.reduce((total, value) => total + value, 0) : null
  const countByFile = result.track_count == null && sessions.length > 1 &&
    sessions.every(({ track_count: count }) => Number.isSafeInteger(count) && count >= 0)
  const trajectoryCount = countByFile
    ? sessions.reduce((sum, session) => sum + session.track_count, 0)
    : result.track_count
  const pageSize = 8
  const pages = Math.ceil(sessions.length / pageSize)
  const selection = sessions.slice(page * pageSize, (page + 1) * pageSize)
  const localTime = yingtian ? new Intl.DateTimeFormat(locale, {
    timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'medium', hourCycle: 'h23',
  }) : null
  const formatTime = (item, end) => {
    const absolute = end ? item.time?.absolute_end : item.time?.absolute_start
    if (absolute) return <time dateTime={absolute}>{localTime
      ? localTime.format(new Date(absolute)) : absolute.replace('T', ' ').replace(/(?:Z|\+00:00)$/, ' UTC')}</time>
    return measured(end ? item.time?.maximum : item.time?.minimum, 's')
  }

  const stats = [
    [text('Total files', 'Tổng số tệp'), number(result.file_count)],
    [text('Observation records', 'Bản ghi quan sát'), number(result.observations), text('One vehicle trajectory can contribute many records.', 'Một quỹ đạo phương tiện có thể có nhiều bản ghi.')],
    [text('Total columns', 'Tổng số cột'), number(result.column_count)],
    countByFile
      ? [text('Distinct trajectories by file', 'Quỹ đạo phân biệt theo tệp'), number(trajectoryCount),
        text('Sum of distinct IDs within each file; the same ID in two files counts twice.',
          'Cộng số mã quỹ đạo phân biệt trong từng tệp. Cùng một mã ở hai tệp được tính hai lần; đây không phải số xe duy nhất toàn dataset.')]
      : [text('Distinct trajectories', 'Quỹ đạo phân biệt'), number(trajectoryCount),
        text('A dataset-wide count requires a verified shared ID scope.', 'Cần xác minh phạm vi định danh chung để đếm quỹ đạo duy nhất toàn dataset.')],
    [text('Vehicle categories', 'Loại phương tiện'), number(result.category_count)],
    [text('Total size', 'Tổng dung lượng'), formatBytes(result.total_bytes, locale)],
    [text('Total observation duration', 'Tổng thời lượng quan sát'), measured(duration, 's'), text('Sum of file durations, not continuous elapsed time.', 'Tổng thời lượng từng tệp, không phải thời gian ghi hình liên tục.')],
    [ingolstadt ? text('Nominal recording frequency', 'Tần suất ghi nhận danh định') : text('Typical recording frequency', 'Tần suất ghi nhận điển hình'),
      measured(ingolstadt ? INGOLSTADT_NOMINAL_HZ : typicalStep == null ? null : 1 / typicalStep, 'Hz'),
      ingolstadt ? text('The official TUMDOT-ING documentation specifies 30 frames per second.', 'Theo tài liệu chính thức của TUMDOT-ING, video được ghi và phân tích ở 30 khung hình/giây.')
        : text('Inverse of the median of the typical time steps across measured files.', 'Nghịch đảo trung vị của bước thời gian điển hình giữa các tệp đo được.')],
  ]

  const sections = [
    ['overview', text('Dataset overview', 'Tổng quan bộ dữ liệu')],
    ['columns', text('Data structure', 'Cấu trúc dữ liệu')],
    ['recordings', text('Time and files', 'Thời gian và tệp')],
    ['feasibility', text('Feature feasibility', 'Khả năng trích xuất đặc trưng')],
  ]

  return <div className="sci-eda__result">
    <nav className="sci-eda__result-links" aria-label={text('Result sections', 'Các mục kết quả')}>
      {sections.map(([id, label]) => <a key={id} href={`#eda-result-${id}`}>
        {label}
      </a>)}
    </nav>
    <section id="eda-result-overview" className="sci-eda__section">
      <h3>{sections[0][1]}</h3>
      {result.observations === 0 && <p role="status">{text('This scope contains no observation records.', 'Phạm vi này không có bản ghi quan sát.')}</p>}
      <dl className="sci-eda__overview">
        {stats.map(([label, value, help], index) => <div key={label}
          className={index === 1 ? 'sci-eda__metric--primary' : undefined} data-unknown={value === unknown}>
          <dt title={help}>{label}</dt><dd>{value}</dd>
        </div>)}
      </dl>
      <EdaMethods step={1} text={text} items={[
        [text('Observation count', 'Số bản ghi quan sát'), 'N = Σ nⱼ',
          text('nⱼ is the count in file j; N is the total. Multiple points can belong to the same vehicle.',
            'nⱼ là số quan sát trong tệp j; N là tổng. Một xe có thể có nhiều điểm quan sát.'),
          observationCounts.length && observationCounts.every(Number.isFinite)
            ? `N = ${observationCounts.slice(0, 3).map(number).join(' + ')}${observationCounts.length > 3
              ? ` + ${number(observationCounts.slice(3).reduce((sum, count) => sum + count, 0))} (${text('remaining files', 'các tệp còn lại')})` : ''} = ${number(result.observations)}` : null],
        [text('File time span', 'Thời lượng một tệp'), 'T = tₘₐₓ − tₘᵢₙ',
          text('tₘᵢₙ and tₘₐₓ are the first and last measured timestamps in seconds. The span can include gaps.',
            'tₘᵢₙ và tₘₐₓ là mốc nhỏ nhất và lớn nhất, tính bằng giây. Thời lượng này có thể chứa khoảng ngắt.'),
          firstTimeSpan ? `${firstTimeSpan.filename}\nT = (${number(firstTimeSpan.time.maximum)}) − (${number(firstTimeSpan.time.minimum)}) ≈ ${number(firstTimeSpan.time.duration_seconds)} s` : null],
      ]} />
    </section>
    <section id="eda-result-columns" className="sci-eda__section">
      <h3>{sections[1][1]}</h3>
      <Table headers={[
        text('Original column', 'Tên cột gốc'), text('Data type', 'Kiểu dữ liệu'), text('Meaning', 'Ý nghĩa'),
        text('Unit', 'Đơn vị'), text('Attribute group', 'Nhóm thuộc tính'),
      ]} rows={visibleColumns.map((column) => {
        const documented = ingolstadt && Object.hasOwn(INGOLSTADT_COLUMNS, column.name.toLowerCase())
          ? INGOLSTADT_COLUMNS[column.name.toLowerCase()] : null
        const [meaning, unit, group] = documented ?? [
          column.meaning, column.unit, column.group === 'Rotation' ? 'Other' : column.group,
        ]
        return [column.name, column.name, term(column.type), term(meaning), term(unit), term(group)]
      })} />
      {result.columns.length > columnLimit && <button type="button" className="btn-secondary"
        aria-expanded={showAllColumns} onClick={() => setShowAllColumns(!showAllColumns)}>
        {showAllColumns ? text('Show fewer columns', 'Thu gọn danh sách cột') :
          text(`Show all ${number(result.columns.length)} columns`, `Xem đủ ${number(result.columns.length)} cột`)}
      </button>}
    </section>
    <section id="eda-result-recordings" className="sci-eda__section">
      <h3>{sections[2][1]}</h3>
      <p>{ingolstadt
        ? text('Each CSV covers one recording interval. Different files are not assumed to form a continuous sequence.',
          'Mỗi CSV chứa một khoảng ghi hình riêng. Không giả định các tệp nối liền nhau.')
        : organization}</p>
      <Table headers={[
        text('File', 'Tên tệp'), text('Size', 'Dung lượng'), text('Records', 'Bản ghi'),
        text('Trajectories', 'Quỹ đạo'), text('Start', 'Bắt đầu'), text('End', 'Kết thúc'),
        text('Duration', 'Thời lượng'),
        ingolstadt ? text('Nominal frame interval', 'Khoảng cách khung hình danh định') : text('Typical step', 'Bước thời gian điển hình'),
        ingolstadt ? text('Nominal frequency', 'Tần suất danh định') : text('Frequency', 'Tần suất'),
      ]} rows={selection.map((item) => [
        item.session_id, item.filename, formatBytes(item.size, locale), number(item.observations), number(item.track_count),
        formatTime(item, false), formatTime(item, true), measured(item.time?.duration_seconds, 's'),
        ingolstadt ? '≈ ' + measured(1 / INGOLSTADT_NOMINAL_HZ, 's') : measured(item.time?.step_seconds, 's'),
        measured(ingolstadt ? INGOLSTADT_NOMINAL_HZ : item.time?.frequency_hz, 'Hz'),
      ])} />
      {pages > 1 && <nav className="sci-eda__pagination" aria-label={text('File pages', 'Trang danh sách tệp')}>
        <button type="button" className="btn-secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>{text('Previous', 'Trước')}</button>
        <span aria-live="polite">{number(page + 1)} / {number(pages)}</span>
        <button type="button" className="btn-secondary" disabled={page + 1 === pages} onClick={() => setPage(page + 1)}>{text('Next', 'Sau')}</button>
      </nav>}
    </section>
    <section id="eda-result-feasibility" className="sci-eda__section">
      <h3>{sections[3][1]}</h3>
      <FeatureFeasibility sessions={sessions} text={text} yingtian={yingtian} />
    </section>
  </div>
}

function EdaWorkspace({ datasetId, fileId }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const { language } = useLanguage()
  const [selectedTab, setTab] = useState(0)
  const featureView = searchParams.get('feature')
  const tab = featureView ? 5 : selectedTab
  const changeFeatureView = (view) => setSearchParams((current) => {
    const next = new URLSearchParams(current)
    if (view) next.set('feature', view)
    else next.delete('feature')
    return next
  })
  const [openedUnivariate, setOpenedUnivariate] = useState(false)
  const [openedQuality, setOpenedQuality] = useState(false)
  const [openedOutliers, setOpenedOutliers] = useState(false)
  const [openedRelationships, setOpenedRelationships] = useState(false)
  const [scope, setScope] = useState('all')
  const [selected, setSelected] = useState([])
  const { source, job, loading, busy, error, run } = useScientistEda(datasetId, fileId)
  const matchesScope = job && (scope === 'all' ? job.scope === 'dataset' :
    job.scope === 'sessions' && selected.length === job.session_ids.length &&
    selected.every((id) => job.session_ids.includes(id)))
  const parts = source?.profile === 'tumdot'
  const yingtian = source?.profile === 'swiftraj_yingtian'
  const text = (en, vi) => language === 'vi' ? vi : en
  const unknown = text('Unknown', 'Chưa xác định')
  const term = (value) => value == null ? unknown : language === 'vi' ? terms[value] ?? value : value
  const locale = language === 'vi' ? 'vi-VN' : 'en-US'
  const formatter = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 })
  const number = (value) => value == null ? unknown : formatter.format(value)
  const organization = parts
    ? text('File parts; a shared recording and continuity have not been verified.',
      'Dữ liệu được tổ chức theo phần tệp; chưa xác minh chúng thuộc cùng một phiên hay ghi liên tục.')
    : yingtian ? text('Each file is a recording session. Time is converted from frame indices using the session cadence; displayed in Nanjing time (UTC+8). Sessions are not assumed continuous.',
      'Mỗi tệp là một phiên. Thời gian được quy đổi từ chỉ số khung hình theo nhịp ghi từng phiên và hiển thị theo giờ Nam Kinh (UTC+8). Không giả định các phiên ghi liên tục.')
    : ['pneuma', 'songdo'].includes(source?.profile)
      ? text('Files are organized by recording session. Session order does not imply continuity.',
        'Tệp được tổ chức theo phiên ghi nhận. Thứ tự phiên không đồng nghĩa với ghi liên tục.')
      : text('File organization is unverified; continuity is not assumed.',
        'Chưa xác minh cách tổ chức tệp; không giả định ghi liên tục.')
  const { groupId: routeGroupId } = useParams()
  const groupId = routeGroupId || searchParams.get('groupId')
  const back = groupId ? `/scientist/datasets/groups/${encodeURIComponent(groupId)}` : '/scientist/datasets'
  const changeScope = (next) => {
    setScope(next)
    setSelected(next === 'single' && source?.sessions[0] ? [source.sessions[0].session_id] : [])
  }

  return <div className="sci-page sci-eda">
    <Link className="sci-back" to={back}><ArrowLeft size={16} />{text('Back to datasets', 'Quay lại dataset')}</Link>
    <section className="admin-card sci-eda__panel">
      <h2><BarChart3 size={22} /> {text('EDA Analysis', 'Phân tích EDA')}{source ? ` · ${source.dataset_name}` : ''}</h2>
      {source && <p>{text('Source', 'Nguồn')}: {source.source} · Batch: {source.batch ?? unknown} · {text('Catalog version', 'Phiên bản danh mục')}: <code title={source.version}>{source.version.slice(0, 12)}</code></p>}
      <nav className="sci-eda__tabs" aria-label={text('EDA steps', 'Các mục EDA')}>
        {tabs.map(([en, vi], index) => <button type="button" className={tab === index ? 'btn-primary' : 'btn-secondary'}
          aria-pressed={tab === index} key={en} onClick={() => {
            setTab(index)
            changeFeatureView(index === 5 ? 'results' : null)
            if (index === 1) setOpenedUnivariate(true)
            if (index === 2) setOpenedRelationships(true)
            if (index === 3) setOpenedQuality(true)
            if (index === 4) setOpenedOutliers(true)
          }}>{text(en, vi)}</button>)}
      </nav>
    </section>
    {openedUnivariate && source && <ScientistUnivariatePanel datasetId={datasetId} fileId={fileId} source={source}
      understanding={job} visible={tab === 1} text={text} number={number} term={term} />}
    {tab === 1 && !source && <p role="status">{loading ? text('Loading dataset…', 'Đang tải dataset…')
      : text('Dataset unavailable.', 'Không tải được dataset.')}</p>}
    {openedQuality && source && <ScientistQualityPanel datasetId={datasetId} fileId={fileId} source={source}
      understanding={job} visible={tab === 3} text={text} number={number} />}
    {tab === 3 && !source && <p role="status">{loading ? text('Loading dataset…', 'Đang tải dataset…')
      : text('Dataset unavailable.', 'Không tải được dataset.')}</p>}
    {openedOutliers && source && <ScientistOutlierPanel datasetId={datasetId} fileId={fileId} source={source}
      understanding={job} visible={tab === 4} text={text} number={number} term={term} />}
    {tab === 4 && !source && <p role="status">{loading ? text('Loading dataset…', 'Đang tải dataset…')
      : text('Dataset unavailable.', 'Không tải được dataset.')}</p>}
    {openedRelationships && source && <ScientistRelationshipPanel datasetId={datasetId} fileId={fileId}
      source={source} visible={tab === 2} text={text} number={number} />}
    {tab === 2 && !source && <p role="status">{loading ? text('Loading dataset…', 'Đang tải dataset…')
      : text('Dataset unavailable.', 'Không tải được dataset.')}</p>}
    {tab === 5 && !source && <p role="status">{error || text('Loading dataset…', 'Đang tải dataset…')}</p>}
    {(tab === 5) && source && <ScientistFeaturePanel key={`${datasetId}:${fileId}:${source.version}`} datasetId={datasetId} fileId={fileId}
      source={source} text={text} number={number} measurement={featureView === 'measurement'}
      onMeasurement={(open) => changeFeatureView(open ? 'measurement' : 'results')} />}
    {tab === 0 && <section className="sci-eda__understanding">
      <h2>{text(...tabs[0])}{source ? ` · ${source.dataset_name}` : ''}</h2>
      {loading && <div className="sci-state" role="status">{text('Loading dataset…', 'Đang tải thông tin dataset…')}</div>}
      {error === 'no-saved-result' && <div className="sci-state" role="status">
        {text('No saved result for this scope and data version. Start an analysis to create one.',
          'Chưa có kết quả lưu cho phạm vi và phiên bản dữ liệu này. Hãy bắt đầu phân tích để tạo kết quả.')}
      </div>}
      {((error !== null && error !== 'no-saved-result') || job?.status === 'FAILED') && <div className="sci-state sci-state--error" role="alert">
        {error === 403 ? text('You do not have access to this dataset.', 'Bạn chưa được cấp quyền truy cập dataset này.')
          : error === 409 ? text('The dataset changed. Start a new analysis.', 'Phiên bản dữ liệu đã thay đổi. Hãy phân tích lại.')
          : text('Could not analyze the selected data. Check file access or try again.',
            'Không thể phân tích dữ liệu đã chọn. Kiểm tra quyền đọc tệp hoặc thử lại.')}
      </div>}
      {source && !source.sessions.length && <div className="sci-state">{text(
        'This dataset has no approved raw CSV sessions available for EDA.',
        'Dataset chưa có phiên CSV gốc đã duyệt để phân tích EDA.',
      )}</div>}
      {!!source?.sessions.length && <div className="sci-eda__controls">
        <form onSubmit={(event) => { event.preventDefault(); run(scope === 'all' ? null : selected) }}>
          <fieldset disabled={busy} className="sci-eda__scope">
            <label className="sci-eda__field">{text('Analysis scope', 'Phạm vi phân tích')}
              <select className="admin-input" value={scope} onChange={(event) => changeScope(event.target.value)}>
                <option value="all">{source.batch_scope ? text('Entire batch', 'Toàn bộ batch') : text('Entire dataset', 'Toàn bộ dataset')}</option>
                <option value="single">{parts ? text('One file part', 'Một phần tệp') : text('One recording session', 'Một phiên ghi hình')}</option>
              </select>
            </label>
            {scope === 'single' && <label className="sci-eda__field">{parts ? text('File part', 'Phần tệp') : text('Recording session', 'Phiên ghi hình')}
              <select className="admin-input" value={selected[0] ?? ''} onChange={(event) => setSelected([event.target.value])}>
                {source.sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.filename}</option>)}
              </select>
            </label>}
            <div className="sci-eda__actions">
              <button type="submit" className="sci-action-chip sci-action-chip--primary" disabled={scope === 'single' && !selected.length}>
                <Play size={15} /> {text('Run analysis', 'Bắt đầu phân tích')}
              </button>
              <button type="button" className="btn-secondary" disabled={scope === 'single' && !selected.length}
                onClick={() => run(scope === 'all' ? null : selected, true)}>
                {text('View saved result', 'Xem kết quả đã lưu')}
              </button>
            </div>
          </fieldset>
        </form>
        {busy && <div role="status">
          {!job || job.status === 'QUEUED' ? text('Preparing analysis…', 'Đang chuẩn bị phân tích…')
            : <><progress value={job.completed_sessions} max={job.total_sessions} aria-label={text('Analysis progress', 'Tiến độ phân tích')} />
              {' '}{job.completed_sessions}/{job.total_sessions} {text('files', 'tệp')} · {number(job.processed_rows)} {text('rows read', 'dòng đã đọc')}</>}
        </div>}
      </div>}
      {matchesScope && job.status === 'COMPLETED' && job.result && <Result key={job.id} job={job} text={text} term={term} number={number} unknown={unknown} organization={organization} locale={locale} yingtian={yingtian} ingolstadt={source?.profile === 'continuous_timelines'} />}
    </section>}
  </div>
}

export default function ScientistEdaPage() {
  const { datasetId, fileId, groupId } = useParams()
  if (groupId) return <BatchEdaWorkspace key={groupId} groupId={groupId} />
  return <EdaWorkspace key={`${datasetId}:${fileId}`} datasetId={datasetId} fileId={fileId} />
}

function BatchEdaWorkspace({ groupId }) {
  const { datasets, isLoading, error } = useGroupDatasets(groupId)
  const { language } = useLanguage()
  if (isLoading) return <div className="sci-state" role="status">{language === 'vi' ? 'Đang tải batch…' : 'Loading batch…'}</div>
  if (error) return <div className="sci-state sci-state--error" role="alert">{error}</div>
  const anchor = datasets[0]
  if (!anchor) return <div className="sci-state">{language === 'vi' ? 'Batch chưa có dataset đã duyệt.' : 'No approved datasets in this batch.'}</div>
  return <EdaWorkspace key={anchor.file_id} datasetId={anchor.dataset_id} fileId={anchor.file_id} />
}
