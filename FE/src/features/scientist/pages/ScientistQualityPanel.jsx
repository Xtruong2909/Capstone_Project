import { useRef, useState } from 'react'
import { Activity, Archive, Play } from 'lucide-react'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useQualityEda } from '../../../hooks/useQualityEda'
import EdaMethods from '../components/EdaMethods'
import './ScientistQualityPanel.css'

const explanations = {
  malformed: ['Malformed source record', 'Bản ghi nguồn sai cấu trúc'],
  missing_id: ['Missing track ID', 'Thiếu mã quỹ đạo'],
  missing_time: ['Missing timestamp', 'Thiếu timestamp'],
  invalid_time: ['Invalid timestamp', 'Timestamp không hợp lệ'],
  invalid_value: ['Value does not match the expected type', 'Giá trị sai kiểu dữ liệu'],
  unsupported_interpolation_code: ['Undocumented interpolation code', 'Mã nội suy không có trong tài liệu'],
  infinite: ['Infinite numeric value', 'Giá trị số vô hạn'],
  coordinate_range: ['Outside verified coordinate bounds', 'Ngoài phạm vi tọa độ đã xác nhận'],
  unknown_category: ['Not in the verified vehicle code list', 'Mã xe không thuộc danh mục đã xác nhận'],
  duplicate_rows: ['Identical repeated observation', 'Quan sát trùng hoàn toàn'],
  duplicate_key: ['Repeated track ID and timestamp', 'Trùng mã quỹ đạo và timestamp'],
}
const orderFiles = (files) => [...files].sort((a, b) =>
  a.filename.localeCompare(b.filename, undefined, { numeric: true }))
const total = (columns, field) => columns.reduce((sum, column) => sum + column[field], 0)
const cells = ({ valid, missing, invalid, unknown = 0 }) => valid + missing + invalid + unknown
const rate = (amount, count) => count ? 100 * amount / count : null
const missingRate = (columns) => rate(total(columns, 'missing'), columns.reduce((sum, col) => sum + cells(col), 0))

function Table({ labels, rows }) {
  return <div className="sci-table-wrap"><table className="sci-table">
    <thead><tr>{labels.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
    <tbody>{rows.map(([id, ...values]) => <tr key={id}>{values.map((value, index) =>
      <td key={index}>{value}</td>)}</tr>)}</tbody>
  </table></div>
}

export function QualityResults({ result, text, number }) {
  const [filter, setFilter] = useState('all')
  const [page, setPage] = useState(0)
  const files = orderFiles(result.files)
  const [fileId, setFileId] = useState(files[0]?.id)
  const fileDetails = useRef(null)
  const file = files.find((item) => item.id === fileId)
  const columns = [...result.columns].sort((a, b) => (rate(b.missing, cells(b)) ?? -1) - (rate(a.missing, cells(a)) ?? -1))
  const visible = columns.filter((column) => filter === 'all' || column[filter] > 0)
  const gaps = (key) => files.some((item) => item.time?.[key])
    ? files.reduce((sum, item) => sum + (item.time?.[key]?.count ?? 0), 0) : null
  const percent = (value) => value == null ? number(null) : `${number(value)}%`
  const interpolation = result.interpolation
  const flagStates = interpolation ? [
    [text('Direct observation (0)', 'Quan sát trực tiếp (0)'), interpolation.valid - interpolation.count],
    [text('Interpolated observation (1)', 'Quan sát nội suy (1)'), interpolation.count],
    [text('Undetermined interpolation state (2)', 'Trạng thái nội suy chưa xác định (2)'), interpolation.unknown ?? 0],
    [text('Missing value', 'Giá trị thiếu'), interpolation.missing ?? 0],
    [text('Invalid format or unsupported code', 'Sai định dạng hoặc mã không được hỗ trợ'), interpolation.invalid ?? 0],
  ] : []
  const flagTotal = flagStates.reduce((sum, [, count]) => sum + count, 0)
  const biggest = [...files].sort((a, b) => (missingRate(b.columns) ?? -1) - (missingRate(a.columns) ?? -1))[0]
  const mostInvalid = [...files].sort((a, b) => total(b.columns, 'invalid') - total(a.columns, 'invalid'))[0]
  const worstTrackFile = [...files].sort((a, b) =>
    (b.time?.tracks?.largest_seconds ?? -1) - (a.time?.tracks?.largest_seconds ?? -1))[0]
  const worstTrack = worstTrackFile?.time?.tracks?.examples[0]
  const reason = (key) => text(...(explanations[key] || [key, key]))
  const pages = Math.ceil(files.length / 8)
  const indicators = [
    [text('Observations', 'Bản ghi quan sát'), result.rows],
    [text('Columns checked', 'Cột được kiểm tra'), columns.length],
    [text('Rows with missing cells', 'Bản ghi có ô thiếu'), result.missing_rows],
    [text('Missing cells', 'Ô bị thiếu'), total(columns, 'missing'), 'missing'],
    [text('Invalid cells', 'Ô không hợp lệ'), total(columns, 'invalid'), 'invalid'],
    [text('Exact duplicate observations', 'Bản ghi trùng hoàn toàn'), result.duplicates],
    [text('Session gaps', 'Khoảng trống cấp tệp/phiên'), gaps('session')],
    [text('Trajectory gaps', 'Khoảng trống cấp quỹ đạo'), gaps('tracks')],
  ]
  const rateChart = visible.filter((col) => cells(col) > 0).map((col) =>
    ({ name: col.name, percent: rate(col.missing, cells(col)) }))
  const gapDetails = (kind) => {
    const gap = file?.time?.[kind]
    if (!gap) return null
    const stats = [
      [text('Longest gap', 'Khoảng dài nhất'), gap.largest_seconds == null ? '—' : `${number(gap.largest_seconds)} s`],
      [text('Total gap duration', 'Tổng thời lượng'), `${number(gap.total_seconds)} s`],
      [text('Estimated missing observations', 'Quan sát thiếu ước tính'), number(gap.estimated_missing)],
      ...(kind === 'tracks' ? [[text('Affected trajectories', 'Quỹ đạo bị ảnh hưởng'), number(gap.affected_tracks)]] : []),
    ]
    return <article className="sci-quality__gap-card">
      <h4>{kind === 'session' ? text('Recording/file gaps', 'Khoảng trống cấp tệp/phiên') : text('Trajectory gaps', 'Khoảng trống cấp quỹ đạo')}</h4>
      <p className="sci-quality__gap-count" data-detected={gap.count > 0}>
        <strong>{number(gap.count)}</strong> {gap.count > 0
          ? text('gaps detected', 'khoảng trống phát hiện')
          : text('gaps detected at this threshold', 'khoảng trống theo ngưỡng này')}
      </p>
      {gap.count > 0 && <dl className="sci-quality__time-metrics">
        {stats.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>}
      {gap.examples.length > 0 && <details><summary>{text('Gap examples', 'Xem ví dụ khoảng trống')}</summary><Table labels={[
        text('Track', 'Quỹ đạo'), text('Start (s)', 'Bắt đầu (s)'), text('End (s)', 'Kết thúc (s)'), text('Span (s)', 'Độ dài (s)'),
      ]} rows={gap.examples.map((entry, i) => [i, entry.track ?? '—', number(entry.from), number(entry.to), number(entry.seconds)])} /></details>}
    </article>
  }
  return <div className="sci-eda__result sci-quality__results">
    <section className="sci-eda__section">
      <h3>2. {text('Data quality overview', 'Tổng quan chất lượng dữ liệu')}</h3>
      {!result.rows && <p role="status">{text('No observations in this scope.', 'Không có bản ghi trong phạm vi này.')}</p>}
      <dl className="sci-eda__overview">{indicators.map(([label, value, issue]) =>
        <div key={label} data-quality-issue={value > 0 ? issue : undefined}><dt>{label}</dt><dd>{number(value)}</dd></div>)}</dl>
      <p className="sci-quality__note">{text('Overall missing-cell rate', 'Tỷ lệ ô thiếu toàn phạm vi')}: <strong>{percent(missingRate(columns))}</strong></p>
    </section>
    <section className="sci-eda__section">
      <h3>3. {text('Missing and invalid data', 'Dữ liệu thiếu và không hợp lệ')}</h3>
      <label className="sci-eda__field sci-quality__filter">{text('Column filter', 'Lọc cột')}
        <select value={filter} onChange={(event) => setFilter(event.target.value)}>
          <option value="all">{text('All columns', 'Tất cả cột')}</option>
          <option value="missing">{text('Columns with missing cells', 'Cột có dữ liệu thiếu')}</option>
          <option value="invalid">{text('Columns with invalid cells', 'Cột có dữ liệu không hợp lệ')}</option>
        </select>
      </label>
      {visible.length ? <Table labels={[
        text('Column', 'Tên cột'), text('Observations', 'Tổng quan sát'), text('Valid', 'Hợp lệ'),
        text('Missing', 'Thiếu'), text('Invalid', 'Không hợp lệ'), text('Undetermined', 'Chưa xác định'), text('Missing rate', 'Tỷ lệ thiếu'),
      ]} rows={visible.map((col) => [col.name, col.name, number(cells(col)), number(col.valid), number(col.missing),
        number(col.invalid), number(col.unknown ?? 0), percent(rate(col.missing, cells(col)))])} />
        : <p role="status">{text('No columns match this filter.', 'Không có cột phù hợp với bộ lọc.')}</p>}
      {rateChart.some((item) => item.percent > 0) && <>
        <h4>{text('Missing rate by column (%)', 'Tỷ lệ ô thiếu theo cột (%)')}</h4>
        <div className="sci-uv__chart"><ResponsiveContainer width="100%" height="100%">
          <BarChart data={rateChart} margin={{ bottom: 24, left: 20 }}>
            <XAxis dataKey="name" minTickGap={22} label={{ value: text('Column', 'Cột'), position: 'insideBottom', offset: -14 }} />
            <YAxis domain={[0, 100]} label={{ value: text('Missing (%)', 'Thiếu (%)'), angle: -90, position: 'insideLeft' }} />
            <Tooltip formatter={percent} /><Bar dataKey="percent" fill="#2563eb" isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer></div>
      </>}
      {Object.keys(result.issues).length > 0
        ? <Table labels={[text('Issue', 'Vấn đề phát hiện'), text('Occurrences', 'Số lần')]}
          rows={Object.entries(result.issues).map(([name, count]) => [name, reason(name), number(count)])} />
        : <p>{text('No issues detected by the enabled rules.', 'Chưa phát hiện vấn đề theo các quy tắc đang áp dụng.')}</p>}
      <small>{text('Reasons count diagnostic events; they are not added to the invalid-cell total.',
        'Lý do là số lần phát hiện, không cộng thêm vào tổng ô không hợp lệ.')}</small>
      <p>{text('Vehicle codes and business bounds are checked only where a verified rule exists.',
        'Chỉ kiểm tra danh mục mã xe và giới hạn nghiệp vụ khi có quy tắc đã xác nhận.')}</p>
    </section>
    <section className="sci-eda__section" ref={fileDetails}>
      <h3>4. {text('Time gaps and interpolation', 'Khoảng trống thời gian và dữ liệu nội suy')}</h3>
      <label className="sci-eda__field sci-quality__filter">{text('File to inspect', 'Tệp cần xem chi tiết')}
        <select value={fileId} onChange={(event) => setFileId(event.target.value)}>
          {files.map((item) => <option value={item.id} key={item.id}>{item.filename}</option>)}
        </select>
      </label>
      {file?.time ? <>
        <dl className="sci-quality__time-metrics sci-quality__cadence">
          <div><dt>{text('Typical time step', 'Bước thời gian điển hình')}</dt><dd>{number(file.time.step)} s</dd></div>
          <div><dt>{text('Recording frequency', 'Tần số ghi nhận')}</dt><dd>{number(file.time.hz)} Hz</dd></div>
          <div><dt>{text('Gap threshold', 'Ngưỡng phát hiện khoảng trống')}</dt><dd>{number(file.time.threshold)} s</dd></div>
        </dl>
        <div className="sci-quality__gap-grid">{gapDetails('session')}{gapDetails('tracks')}</div>
      </> : <p>{text('No confirmed timestamp unit or not enough distinct timestamps.',
        'Chưa xác nhận đơn vị timestamp hoặc không đủ timestamp phân biệt.')}</p>}
      <EdaMethods step={4} text={text} items={[
        [text('Missing-cell rate', 'Tỷ lệ ô thiếu'), 'p = (M / N) × 100%',
          text('M counts missing cells; N counts all checked cells, not rows.',
            'M là số ô thiếu; N là tổng số ô đã kiểm tra, không phải số dòng.'),
          missingRate(columns) == null ? null : `p = (${number(total(columns, 'missing'))} / ${number(columns.reduce((sum, col) => sum + cells(col), 0))}) × 100% ≈ ${percent(missingRate(columns))}`],
        [text('Time gap threshold', 'Ngưỡng khoảng trống thời gian'), 'T = k × Δt\nGap when tᵢ − tᵢ₋₁ > T',
          text('k is the selected multiplier; Δt is the typical step from metadata or the median positive difference. A gap is a signal, not proof of missing data. Missing counts are estimated only from at least 10 intervals with at least 90% within ±5% of the typical step.',
            'k là hệ số đã chọn; Δt là bước điển hình từ metadata hoặc trung vị các chênh lệch dương. Khoảng trống không khẳng định mất dữ liệu. Chỉ ước tính số thiếu khi có ít nhất 10 khoảng và ít nhất 90% nằm trong ±5% bước điển hình.'),
          Number.isFinite(file?.time?.threshold) ? `${file.filename}\nT = ${number(result.multiplier)} × ${number(file.time.step)} ≈ ${number(file.time.threshold)} s` : null],
      ]} />
      {interpolation && <>
        <h4>{text('Interpolation', 'Dữ liệu nội suy')}</h4>
        <Table labels={[text('State', 'Trạng thái'), text('Records', 'Bản ghi'), text('Share of all flag cells', 'Tỷ lệ trên tổng số ô cờ')]}
          rows={flagStates.map(([label, count]) => [label, label, number(count), percent(rate(count, flagTotal))])} />
        {interpolation.unknown > 0 && <p role="note">{text(
          'Code 2 requires confirmation from the dataset authors or metadata. These trajectory records are retained.',
          'Ý nghĩa mã 2 cần được xác minh từ tác giả hoặc metadata của dataset. Các bản ghi quỹ đạo này vẫn được giữ nguyên.',
        )}</p>}
        {interpolation.values?.length > 0 && <Table
          labels={[text('Original flag value', 'Giá trị cờ gốc'), text('Records', 'Bản ghi')]}
          rows={interpolation.values.map(({ value, count }, index) => [index,
            value == null || value === '' ? text('(empty)', '(trống)') : value, number(count)])} />}
        {file?.interpolation && <p>{file.filename} · {text('Tracks containing interpolated records', 'Quỹ đạo có bản ghi nội suy')}: {number(file.interpolation.tracks)}</p>}
      </>}
    </section>
    <section className="sci-eda__section">
      <h3>5. {text('Files and findings', 'Chi tiết theo tệp và nhận xét')}</h3>
      <Table labels={[
        text('File', 'Tệp'), text('Records', 'Bản ghi'), text('Missing cells', 'Ô thiếu'), text('Missing rate', 'Tỷ lệ thiếu'),
        text('Invalid cells', 'Ô không hợp lệ'), text('Duplicates', 'Trùng lặp'), text('Gaps: session / track', 'Khoảng trống: phiên / quỹ đạo'),
        text('Interpolated', 'Tỷ lệ nội suy'),
      ]} rows={files.slice(page * 8, page * 8 + 8).map((item) => [
        item.id, <button type="button" className="btn-secondary" onClick={() => {
          setFileId(item.id)
          fileDetails.current?.scrollIntoView({ block: 'start' })
        }}>{item.filename}</button>,
        number(item.rows), number(total(item.columns, 'missing')), percent(missingRate(item.columns)),
        number(total(item.columns, 'invalid')), number(item.duplicates),
        `${number(item.time?.session?.count)} / ${number(item.time?.tracks?.count)}`,
        percent(rate(item.interpolation?.count, item.interpolation?.valid)),
      ])} />
      {pages > 1 && <nav className="sci-eda__pagination">
        <button type="button" className="btn-secondary" disabled={!page} onClick={() => setPage(page - 1)}>{text('Previous', 'Trước')}</button>
        <span>{page + 1}/{pages}</span>
        <button type="button" className="btn-secondary" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>{text('Next', 'Sau')}</button>
      </nav>}
      {file && <details key={file.id}><summary>{text('Observed examples', 'Ví dụ thực tế')} · {file.filename}</summary>
        <Table labels={[text('Issue', 'Vấn đề'), text('Row', 'Dòng'), text('Column', 'Cột'), text('Example value', 'Giá trị minh họa')]}
          rows={Object.entries(file.examples).flatMap(([name, items]) => items.map((item, index) =>
            [`${name}-${index}`, reason(name), number(item.row), item.column ?? '—', item.value ?? '—']))} />
        {!Object.keys(file.examples).length && <p>{text('No examples under the enabled rules.', 'Không có ví dụ theo quy tắc đã áp dụng.')}</p>}
      </details>}
      <ul>
        {columns[0]?.missing > 0 && <li>{text('Highest missing rate by column', 'Cột có tỷ lệ thiếu cao nhất')}: {columns[0].name} ({percent(rate(columns[0].missing, cells(columns[0])))}).</li>}
        {biggest && missingRate(biggest.columns) > 0 && <li>{text('Highest missing rate by file', 'Tệp có tỷ lệ thiếu cao nhất')}: {biggest.filename} ({percent(missingRate(biggest.columns))}).</li>}
        {mostInvalid && total(mostInvalid.columns, 'invalid') > 0 && <li>
          {text('File with most invalid cells', 'Tệp có nhiều ô không hợp lệ nhất')}: {mostInvalid.filename} ({number(total(mostInvalid.columns, 'invalid'))}).
        </li>}
        {worstTrack && <li>{text('Longest observed trajectory gap', 'Khoảng trống quỹ đạo dài nhất')}: {number(worstTrack.seconds)} s
          {' · '}{worstTrackFile.filename} · {text('Track', 'Quỹ đạo')} {worstTrack.track}.</li>}
        {interpolation && <li>{text('Interpolation rate among known flags', 'Tỷ lệ nội suy trong số cờ hợp lệ')}: {percent(rate(interpolation.count, interpolation.valid))}.</li>}
        <li>{text('Review affected fields, source file provenance and recording cadence before feature extraction. No data was changed.',
          'Kiểm tra cột bị ảnh hưởng, nguồn gốc tệp và nhịp ghi hình trước khi trích xuất đặc trưng. Dữ liệu không bị thay đổi.')}</li>
      </ul>
    </section>
  </div>
}

export default function ScientistQualityPanel({ datasetId, fileId, source, understanding, visible, text, number }) {
  const quality = useQualityEda()
  const [scope, setScope] = useState('all')
  const [selected, setSelected] = useState([])
  const [factor, setFactor] = useState('1.5')
  const [submitted, setSubmitted] = useState('')
  const sessions = orderFiles(source.sessions)
  const ids = scope === 'all' ? null : sessions.filter((item) => selected.includes(item.session_id)).map((item) => item.session_id)
  const multiplier = Number(factor)
  const key = JSON.stringify([ids, multiplier])
  const valid = sessions.length > 0 && (scope === 'all' || ids.length >= (scope === 'one' ? 1 : 2)) &&
    Number.isFinite(multiplier) && multiplier > 1 && multiplier <= 20
  const run = (cachedOnly) => {
    setSubmitted(key)
    const covered = ids || sessions.map((item) => item.session_id)
    const hint = understanding?.status === 'COMPLETED' && covered.every((id) => understanding.session_ids.includes(id)) ? understanding : null
    quality.run({ dataset: datasetId, file: fileId, selected: ids, multiplier, cachedOnly, hint })
  }
  const progress = quality.busy ? quality.job : null
  const progressLabel = text('Files checked', 'Tệp đã kiểm tra')
  return <section className="sci-eda__understanding sci-uv sci-quality" hidden={!visible}>
    <h2>{text('Missing and invalid data analysis', 'Phân tích dữ liệu thiếu và không hợp lệ')}</h2>
    <section className="sci-eda__section sci-quality__config">
      <h3>1. {text('Analysis scope', 'Cấu hình phạm vi phân tích')}</h3>
      <fieldset className="sci-eda__scope sci-quality__scope" disabled={quality.busy}>
        <label className="sci-eda__field">{text('Scope', 'Phạm vi')}
          <select value={scope} onChange={(event) => {
            setScope(event.target.value)
            setSelected(event.target.value === 'one' && sessions.length ? [sessions[0].session_id] : [])
          }}>
            <option value="all">{source.batch_scope ? text('Entire batch', 'Toàn bộ batch') : text('Entire dataset', 'Toàn bộ dataset')}</option>
            <option value="one">{text('One file or recording', 'Một phần tệp hoặc phiên ghi nhận')}</option>
            <option value="compare">{text('Compare files or recordings', 'So sánh các phần tệp hoặc phiên')}</option>
          </select>
        </label>
        <label className="sci-eda__field">{text('Gap threshold multiplier', 'Hệ số ngưỡng khoảng trống')}
          <input type="number" min="1" max="20" step="any" value={factor} onChange={(event) => setFactor(event.target.value)} />
          <small>{text('Greater than 1, up to 20', 'Lớn hơn 1, tối đa 20')}</small>
        </label>
        {scope === 'one' && <label className="sci-eda__field">{text('File', 'Tệp')}
          <select value={selected[0] || ''} onChange={(event) => setSelected([event.target.value])}>
            {sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.filename}</option>)}
          </select></label>}
        {scope === 'compare' && <div className="sci-uv__choices">
          {sessions.map((item) => <label key={item.session_id}>
            <input type="checkbox" checked={selected.includes(item.session_id)} onChange={(event) =>
              setSelected(event.target.checked ? [...selected, item.session_id] : selected.filter((id) => id !== item.session_id))} />
            {' '}{item.filename}</label>)}
        </div>}
        <div className="sci-uv__actions">
          <button type="button" className="btn-primary" disabled={!valid} onClick={() => run(false)}>
            <Play size={15} aria-hidden="true" />{text('Start analysis', 'Bắt đầu phân tích')}
          </button>
          <button type="button" className="btn-secondary" disabled={!valid} onClick={() => run(true)}>
            <Archive size={15} aria-hidden="true" />{text('View saved result', 'Xem kết quả đã lưu')}
          </button>
        </div>
      </fieldset>
      {!sessions.length && <p role="status">{text('No approved source files.', 'Không có tệp nguồn đã duyệt.')}</p>}
      {quality.busy && <div className="sci-quality__progress">
        <strong role="status"><Activity size={16} aria-hidden="true" />{quality.preparing
          ? text('Preparing file metadata…', 'Đang chuẩn bị thông tin tệp…')
          : text('Checking data quality…', 'Đang kiểm tra chất lượng dữ liệu…')}</strong>
        <progress aria-label={progressLabel} value={progress?.completed_sessions} max={progress?.total_sessions || 1} />
        {progress && <div className="sci-quality__progress-counts">
          <span>{progressLabel}: <b>{number(progress.completed_sessions)} / {number(progress.total_sessions)}</b></span>
          <span>{text('Observations read', 'Bản ghi đã đọc')}: <b>{number(progress.processed_rows)}</b></span>
        </div>}
      </div>}
      {quality.error && submitted === key && <p role={quality.error.status === 404 && quality.error.cachedOnly ? 'status' : 'alert'}>
        {quality.error.status === 404 && quality.error.cachedOnly
          ? text('No saved result for this scope and threshold.', 'Chưa có kết quả lưu cho phạm vi và ngưỡng này.')
          : text('Could not analyze this scope. Check the source files and try again.', 'Không thể phân tích phạm vi này. Kiểm tra tệp nguồn và thử lại.')}
      </p>}
      {quality.job?.status === 'FAILED' && submitted === key && <p role="alert">{text('Analysis failed.', 'Phân tích thất bại.')}</p>}
    </section>
    {quality.job?.status === 'COMPLETED' && submitted === key && <QualityResults key={quality.job.id} result={quality.job.result} text={text} number={number} />}
  </section>
}
