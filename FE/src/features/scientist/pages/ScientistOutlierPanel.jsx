import { useEffect, useState } from 'react'
import { useOutlierEda } from '../../../hooks/useOutlierEda'
import { useUnivariateAnalysis } from '../../../hooks/useUnivariateAnalysis'
import OutlierResults from './OutlierResults'

const preferred = ['Velocity', 'Acceleration', 'Dimension', 'Position']

export default function ScientistOutlierPanel({ datasetId, fileId, source, understanding, visible, text, number, term }) {
  const schema = useUnivariateAnalysis()
  const { prepare, reset } = schema
  const analysis = useOutlierEda(datasetId, fileId)
  const [session, setSession] = useState('')
  const [column, setColumn] = useState('')
  const [method, setMethod] = useState('iqr')
  const [threshold, setThreshold] = useState('1.5')
  const [submitted, setSubmitted] = useState('')
  const [retry, setRetry] = useState(0)
  const sessions = [...source.sessions].sort((a, b) => a.filename.localeCompare(b.filename, undefined, { numeric: true }))
  const scopeAvailable = Boolean(sessions.length)
  const hint = understanding?.status === 'COMPLETED' &&
    (session ? understanding.session_ids.includes(session) : understanding.scope === 'dataset') ? understanding.id : undefined
  useEffect(() => {
    if (!scopeAvailable) return
    const timer = setTimeout(() => prepare({ dataset_id: datasetId, file_id: fileId,
      session_ids: session ? [session] : null, profile_id: hint }), 250)
    return () => clearTimeout(timer)
  }, [datasetId, fileId, session, scopeAvailable, hint, prepare, retry])
  const profile = schema.profiles[0]
  const variables = (profile?.variables || []).filter((item) => item.kind === 'numeric')
  const groups = [...new Set([...preferred, ...variables.map((item) => item.group)])]
  const selected = variables.find((item) => item.name === column) ||
    groups.map((group) => variables.find((item) => item.group === group)).find(Boolean)
  const configuration = { session_id: session || null, profile_id: profile?.profile_id, column: selected?.name,
    method, threshold: Number(threshold) }
  const key = JSON.stringify(configuration)
  const ready = selected && Number(threshold) > 0 && Number(threshold) <= 100
  const submit = (cachedOnly) => {
    setSubmitted(key)
    analysis.run({ ...configuration, cached_only: cachedOnly })
  }
  const busy = Boolean(schema.busy || analysis.busy)
  return <section className="sci-eda__understanding sci-uv" hidden={!visible}>
    <h2>{text('Outlier detection', 'Phát hiện ngoại lệ')}</h2>
    <section className="sci-eda__section">
      <h3>1. {text('Analysis configuration', 'Cấu hình phân tích')}</h3>
      <fieldset className="sci-eda__scope" disabled={analysis.busy}>
        <label className="sci-eda__field">{text('Threshold scope', 'Phạm vi tính ngưỡng')}
          <select value={session} onChange={(event) => { reset(); setSession(event.target.value) }}>
            <option value="">{source.batch_scope
              ? text('Entire batch (common thresholds)', 'Toàn bộ batch (ngưỡng chung)')
              : text('Entire dataset (common thresholds)', 'Toàn bộ dataset (ngưỡng chung)')}</option>
            {sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.filename}</option>)}
          </select>
        </label>
        {selected && <label className="sci-eda__field">{text('Quantitative variable', 'Biến định lượng')}
          <select value={selected.name} onChange={(event) => setColumn(event.target.value)}>
            {groups.map((group) => {
              const choices = variables.filter((item) => item.group === group)
              return choices.length > 0 && <optgroup key={group} label={term(group)}>
                {choices.map((item) => <option key={item.name} value={item.name}>
                  {item.name}{item.unit ? ` · ${item.unit}` : ''}
                </option>)}
              </optgroup>
            })}
          </select>
        </label>}
        <div className="sci-uv__actions">
          <label>{text('Method', 'Phương pháp')} <select value={method} onChange={(event) => {
            setMethod(event.target.value)
            setThreshold(event.target.value === 'iqr' ? '1.5' : '3')
          }}><option value="iqr">IQR</option><option value="zscore">Z-score</option></select></label>
          <label>{text('Threshold multiplier', 'Hệ số ngưỡng')} <input type="number" min="0.01" max="100" step="any"
            value={threshold} onChange={(event) => setThreshold(event.target.value)} /></label>
        </div>
        <div className="sci-uv__actions">
          <button type="button" className="btn-primary" disabled={!ready || busy} onClick={() => submit(false)}>{text('Start analysis', 'Bắt đầu phân tích')}</button>
          <button type="button" className="btn-secondary" disabled={!ready || busy} onClick={() => submit(true)}>{text('View saved result', 'Xem kết quả đã lưu')}</button>
        </div>
      </fieldset>
      {!scopeAvailable && <p>{text('No approved source files.', 'Không có tệp nguồn đã duyệt.')}</p>}
      {profile && !variables.length && <p>{text('No suitable quantitative variables.', 'Không có biến định lượng phù hợp.')}</p>}
      {schema.busy && <p role="status">{text('Loading variables from Data Understanding…', 'Đang tải biến từ Hiểu dữ liệu…')}</p>}
      {schema.error && <p role="alert">{text('Could not load Data Understanding.', 'Không tải được kết quả Hiểu dữ liệu.')}
        {' '}<button type="button" className="btn-secondary" onClick={() => setRetry(retry + 1)}>{text('Retry', 'Thử lại')}</button></p>}
      {analysis.busy && <div role="status">
        {text('Analyzing potential outliers…', 'Đang phân tích ngoại lệ tiềm năng…')}{' '}
        {analysis.job && <>
          <progress value={analysis.job.completed_sessions} max={analysis.job.total_sessions} />
          {number(analysis.job.completed_sessions)}/{number(analysis.job.total_sessions)} {text('files', 'tệp')} · {number(analysis.job.processed_rows)} {text('observations read', 'quan sát đã đọc')}
        </>}
      </div>}
      {submitted === key && analysis.error && <p role="alert">{analysis.error.status === 404 && analysis.error.cachedOnly
        ? text('No saved result for this configuration.', 'Chưa có kết quả lưu cho cấu hình này.')
        : text('Could not analyze this scope. Verify access and data version.', 'Không thể phân tích. Kiểm tra quyền truy cập và phiên bản dữ liệu.')}</p>}
      {submitted === key && analysis.job?.status === 'FAILED' && <p role="alert">{text('Analysis failed. Try again.', 'Phân tích thất bại. Hãy thử lại.')}</p>}
    </section>
    {submitted === key && analysis.job?.status === 'COMPLETED' && <OutlierResults key={analysis.job.id}
      datasetId={datasetId} fileId={fileId} job={analysis.job} text={text} number={number} />}
  </section>
}
