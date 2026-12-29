import { useEffect, useMemo, useState } from 'react'
import { useUnivariateAnalysis } from '../../../hooks/useUnivariateAnalysis'
import UnivariateResults from './UnivariateResults'

const groups = [
  ['Velocity', 'Velocity', 'Vận tốc'],
  ['Acceleration', 'Acceleration', 'Gia tốc'],
  ['Distance', 'Travel distance', 'Quãng đường'],
  ['Position', 'Coordinates and position', 'Tọa độ và vị trí'],
  ['Dimension', 'Vehicle dimensions', 'Kích thước phương tiện'],
  ['Rotation', 'Rotation', 'Góc quay'],
  ['Vehicle Category', 'Vehicle category', 'Loại phương tiện'],
  ['Other', 'Other attributes', 'Thuộc tính khác'],
]

const pneumaLabels = {
  avg_speed: ['Average speed', 'Vận tốc trung bình'],
  speed: ['Instantaneous speed', 'Vận tốc tức thời'],
  lon_acc: ['Longitudinal acceleration', 'Gia tốc dọc'],
  lat_acc: ['Lateral acceleration', 'Gia tốc ngang'],
  traveled_d: ['Total distance traveled', 'Tổng quãng đường di chuyển'],
  type: ['Vehicle type', 'Loại phương tiện'],
}

function variableGroup(variable) {
  return groups.some(([key]) => key === variable.group) ? variable.group : 'Other'
}

export default function ScientistUnivariatePanel({ datasetId, fileId, source, understanding, visible, text, number, term }) {
  const analysis = useUnivariateAnalysis()
  const { prepare, reset } = analysis
  const [scope, setScope] = useState('dataset')
  const [files, setFiles] = useState([])
  const [selectedColumn, setSelectedColumn] = useState('')
  const [lastConfig, setLastConfig] = useState(null)
  const [retry, setRetry] = useState(0)
  const parts = source.profile === 'tumdot'
  const sessions = useMemo(() => [...source.sessions].sort((a, b) =>
    a.filename.localeCompare(b.filename, undefined, { numeric: true })), [source.sessions])
  const selected = sessions.filter((item) => files.includes(item.session_id)).map((item) => item.session_id)
  const validScope = scope === 'dataset' ? sessions.length > 0 :
    scope === 'file' ? selected.length === 1 : selected.length >= 2 && selected.length <= 22
  const selectionKey = JSON.stringify(scope === 'dataset' ? null : selected)
  const requested = scope === 'dataset' ? sessions.map((item) => item.session_id) : selected
  const profileId = understanding?.status === 'COMPLETED' &&
    requested.every((id) => understanding.session_ids.includes(id)) ? understanding.id : undefined

  useEffect(() => {
    if (!validScope) return
    const timer = setTimeout(() => {
      prepare({ dataset_id: datasetId, file_id: fileId, session_ids: JSON.parse(selectionKey), profile_id: profileId })
    }, 300)
    return () => clearTimeout(timer)
  }, [datasetId, fileId, profileId, selectionKey, validScope, retry, prepare])

  const profile = analysis.profiles[0]
  const variables = (profile?.variables || []).filter((variable) =>
    variable.kind !== 'time' && (scope !== 'compare' || variable.present_in_all !== false))
  const defaultColumn = variables.find((item) => item.kind === 'numeric') || variables.find((item) => item.kind === 'category')
  const column = variables.find((item) => item.name === selectedColumn) || defaultColumn || variables[0]
  const variableLabel = (variable) => {
    const label = source.profile === 'pneuma' && pneumaLabels[variable.name.toLowerCase()]
    return label ? `${variable.name} – ${text(...label)}` : variable.name
  }
  const configuration = profile && column ? {
    scopes: (scope === 'compare' ? selected.map((id) => [id]) : [JSON.parse(selectionKey)])
      .map((ids) => ({ dataset_id: datasetId, file_id: fileId, profile_id: profile.profile_id, session_ids: ids, column: column.name })),
  } : null
  const configKey = JSON.stringify(configuration)
  const completed = analysis.job?.status === 'COMPLETED' && configKey === lastConfig

  const changeFiles = (next) => { reset(); setFiles(next) }
  const changeScope = (next) => {
    reset()
    setScope(next)
    setFiles(next === 'file' && sessions[0] ? [sessions[0].session_id] : [])
  }
  const run = (cachedOnly) => {
    setLastConfig(configKey)
    analysis.run({ ...configuration, cached_only: cachedOnly })
  }
  const error = analysis.error
  return <section className="sci-eda__understanding sci-uv" hidden={!visible}>
    <h2>{text('Univariate Analysis', 'Phân tích từng biến')}</h2>
    <section className="sci-eda__section">
      <h3>1. {text('Analysis configuration', 'Cấu hình phân tích')}</h3>
      <fieldset className="sci-eda__scope">
        <label className="sci-eda__field">{text('Scope', 'Phạm vi')}
          <select value={scope} onChange={(event) => changeScope(event.target.value)}>
            <option value="dataset">{source.batch_scope ? text('Entire batch', 'Toàn bộ batch') : text('Entire dataset', 'Toàn bộ dataset')}</option>
            <option value="file">{parts ? text('One file part', 'Một phần tệp') : text('One recording', 'Một phiên ghi nhận')}</option>
            <option value="compare">{parts ? text('Compare file parts', 'So sánh các phần tệp') : text('Compare recordings', 'So sánh các phiên ghi nhận')}</option>
          </select>
        </label>
        {scope === 'file' && <label className="sci-eda__field">{text('File or recording', 'Tệp hoặc phiên ghi nhận')}
          <select value={files[0] || ''} onChange={(event) => changeFiles([event.target.value])}>
            {sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.filename}</option>)}
          </select>
        </label>}
        {scope === 'compare' && <div className="sci-uv__choices">
          {sessions.map((item) => <label key={item.session_id}>
            <input type="checkbox" checked={files.includes(item.session_id)}
              onChange={(event) => changeFiles(event.target.checked ? [...files, item.session_id] :
                files.filter((id) => id !== item.session_id))} /> {item.filename}
          </label>)}
        </div>}
        {scope === 'compare' && !validScope && <small>{text('Select 2 to 22 files or recordings.', 'Chọn từ 2 đến 22 phần tệp hoặc phiên.')}</small>}
        {!sessions.length && <p role="status">{text('No approved files to analyze.', 'Không có tệp đã duyệt để phân tích.')}</p>}
        {profile && !variables.length && <p role="status">{text('No suitable shared variable was found.', 'Không có biến chung phù hợp để phân tích.')}</p>}
        {column && <label className="sci-eda__field">{text('Variable', 'Biến phân tích')}
          <select value={column.name} disabled={Boolean(analysis.busy)} onChange={(event) => setSelectedColumn(event.target.value)}>
            {groups.map(([group, en, vi]) => {
              const entries = variables.filter((variable) => variableGroup(variable) === group)
              return entries.length > 0 && <optgroup key={group} label={text(en, vi)}>
                {entries.map((variable) => <option value={variable.name} key={variable.name}>
                  {variable.components ? text('Horizontal speed (derived)', 'Độ lớn vận tốc ngang (tính toán)') : variableLabel(variable)}
                  {variable.unit && variable.unit !== 'No unit' ? ` · ${term(variable.unit)}` : ''}
                </option>)}
              </optgroup>
            })}
          </select>
        </label>}
        {configuration && <div className="sci-uv__actions">
          <button className="btn-primary" disabled={Boolean(analysis.busy)} type="button" onClick={() => run(false)}>{text('Start analysis', 'Bắt đầu phân tích')}</button>
          <button className="btn-secondary" disabled={Boolean(analysis.busy)} type="button" onClick={() => run(true)}>{text('View saved result', 'Xem kết quả đã lưu')}</button>
        </div>}
      </fieldset>
      {analysis.busy && <div role="status">
        {analysis.busy === 'profile' ? text('Loading variables from Data Understanding…', 'Đang tải biến từ Hiểu dữ liệu…')
          : analysis.job ? <>
            <progress value={analysis.job.completed_files} max={analysis.job.total_files} />
            {' '}{analysis.job.completed_files}/{analysis.job.total_files} {text('files', 'tệp')} · {number(analysis.job.rows_read)} {text('observations read', 'quan sát đã đọc')}
          </> : text('Checking existing results…', 'Đang kiểm tra kết quả đã lưu…')}
      </div>}
      {error && <p role="alert">{error.status === 404 && error.action === 'cache'
        ? text('No saved result for this configuration.', 'Chưa có kết quả lưu cho cấu hình này.')
        : text('Could not load or analyze this scope. Check the selected files and access.',
          'Không thể tải hoặc phân tích phạm vi này. Hãy kiểm tra tệp đã chọn và quyền truy cập.')}
        {error.action === 'profile' && <button className="btn-secondary" type="button" onClick={() => setRetry(retry + 1)}>
          {text('Retry', 'Thử lại')}
        </button>}
      </p>}
      {analysis.job?.status === 'FAILED' && <p role="alert">{text('Analysis failed. Try again.', 'Phân tích thất bại. Hãy thử lại.')}</p>}
    </section>
    {completed && <UnivariateResults key={analysis.job.id} result={analysis.job.result} text={text} number={number} />}
  </section>
}
