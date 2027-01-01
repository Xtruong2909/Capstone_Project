import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Trees } from 'lucide-react'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { isForestActive, useMayflyForest } from '../../../hooks/useMayflyForest'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import { DEFAULT_FOREST, forestFields, forestPayload, PARAMETERS } from '../utils/mayflyForestParameters'
import '../components/MayflyAssessment.css'
import './MayflyTemporalAggregationPage.css'
import './MayflyNormalizationPage.css'
import './MayflyForestPage.css'

const format = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 }).format
const titles = { A1: 'RF_30s', A2: 'RF_5min', A3: 'RF_15min' }
const labels = { queued: 'Chờ', running: 'Đang chạy', stopping: 'Đang dừng', stopped: 'Đã dừng',
  completed: 'Hoàn thành', interrupted: 'Gián đoạn', failed: 'Lỗi' }
const resolutions = { '30s': '30 giây', '5min': '5 phút', '15min': '15 phút' }
const timestamp = value => value ? new Date(value).toLocaleString('vi-VN') : '—'
const parameterValue = value => value === null ? 'None' : String(value)

function Table({ headers, rows }) {
  return <div className="mayfly-assessment__table"><table>
    <thead><tr>{headers.map(header => <th key={header}>{header}</th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={row[0]}>{row.map((cell, index) => <td key={headers[index]}>{cell}</td>)}</tr>)}</tbody>
  </table></div>
}

function ParameterEditor({ fields, update, label }) {
  return <div className="mayfly-forest__editor">
    <h3>{label}</h3>
    <Table headers={['Tham số', 'Giá trị chọn']}
      rows={PARAMETERS.map(field => [
        field.name,
        field.choices
          ? <select aria-label={label + ' ' + field.name} value={fields[field.name] ?? ''} onChange={event => update(field.name, event.target.value)}>
            <option value="">Chọn…</option>{field.choices.map(value => <option key={value}>{value}</option>)}
          </select>
          : <input aria-label={label + ' ' + field.name}
            disabled={field.name === 'max_samples' && fields.bootstrap === 'false'}
            placeholder={field.name === 'max_samples' && fields.bootstrap === 'false' ? 'Không dùng' : undefined}
            value={field.name === 'max_samples' && fields.bootstrap === 'false' ? '' : fields[field.name] ?? ''}
            onChange={event => update(field.name, event.target.value)} />,
      ])} />
  </div>
}

function Results({ groupId, run, request, busy, reload }) {
  const models = Object.entries(run.models)
  const active = isForestActive(run)
  const unsavedModels = models.filter(([, model]) => !model.saved).map(([, model]) => model.name)
  const signature = model => JSON.stringify([model.params, model.param_types])
  const reference = signature(models[0][1])
  const different = models.some(([, model]) => signature(model) !== reference)
  const allParams = [...new Set(models.flatMap(([, model]) => Object.keys(model.effective_params || model.params)))]
  return <section className="mayfly-assessment__card">
    <h2>{run.name}</h2>
    <p>Experiment ID: <code>{run.id}</code> · {labels[run.status]} · Detector {run.normalization_settings.detector}</p>
    <p>Bắt đầu: {timestamp(run.started_at)} · Kết thúc: {timestamp(run.ended_at)} · Thời lượng: {run.seconds == null ? '—' : format(run.seconds) + ' s'}</p>
    {different && <p role="alert">Các mô hình dùng siêu tham số khác nhau. Không thể quy mọi khác biệt cho độ phân giải thời gian.</p>}
    <Table headers={['Mô hình', 'Độ phân giải', 'Trạng thái', 'Bắt đầu', 'Kết thúc', 'Thời lượng', 'Mẫu Train', 'Đặc trưng', 'Cây đã fit', 'Dung lượng', 'Đường dẫn lưu']}
      rows={models.map(([, model]) => [model.name, resolutions[model.resolution], labels[model.status],
        timestamp(model.started_at), timestamp(model.ended_at), model.seconds == null ? '—' : format(model.seconds) + ' s',
        ...model.train.map(format), model.trees + ' / ' + model.params.n_estimators,
        model.bytes == null ? '—' : format(model.bytes / 1048576) + ' MiB', model.path || '—'])} />
    {models.map(([key, model]) => <div key={key} className="mayfly-forest__progress">
      <label>{model.name} · {model.trees} / {model.params.n_estimators} cây
        <progress value={model.trees} max={model.params.n_estimators} />
      </label>
      {model.error && <p role="alert">{model.error}</p>}
      {model.status === 'completed' && <button className="sci-action-chip" disabled={model.saved || active || busy}
        onClick={() => request(api => api.saveModel(run.id, key), true)}>{model.saved ? 'Đã lưu mô hình' : 'Lưu mô hình ' + model.name}</button>}
    </div>)}
    <details>
      <summary>So sánh cấu hình Random Forest đã sử dụng</summary>
      <Table headers={['Siêu tham số', ...models.map(([, model]) => model.name)]}
        rows={allParams.map(name => [
          name, ...models.map(([, model]) => {
            const value = (model.effective_params || model.params)[name]
            return value === undefined ? '—' : parameterValue(value)
          }),
        ])} />
    </details>
    <div className="mayfly-temporal__pagination">
      {active
        ? <button className="sci-action-chip" disabled={busy || run.status === 'stopping'} onClick={() => request(api => api.stop(run.id), true)}>Dừng huấn luyện</button>
        : <button className="sci-action-chip" disabled={busy} onClick={() => reload(run)}>Nạp để huấn luyện lại</button>}
      <button className="sci-training-button" disabled={run.confirmed || busy || run.status !== 'completed' || unsavedModels.length > 0}
        onClick={() => request(api => api.confirm(run.id), true)}>{run.confirmed ? 'Đã xác nhận' : 'Xác nhận kết quả huấn luyện'}</button>
    </div>
    {run.status === 'completed' && !run.confirmed && unsavedModels.length > 0 &&
      <p role="status">Cần lưu {unsavedModels.join(', ')} trước khi xác nhận kết quả.</p>}
    {run.status === 'stopping' && <p role="status">Đang dừng sau nhóm cây hiện tại. Không lưu mô hình chưa hoàn thành.</p>}
    {run.confirmed && <div className="mayfly-temporal__pagination">
      <Link className="sci-training-button"
        to={'/scientist/datasets/groups/' + groupId + '/mayfly-evaluation-workflow?experiment=' + run.id}>
        Tiếp tục: Historical Average
      </Link>
    </div>}
  </section>
}

function ForestWorkspace({ groupId, preferred, preferredExperiment }) {
  const { state, run, setRun, error, busy, active, request } = useMayflyForest(groupId, preferredExperiment)
  const [datasetId, setDatasetId] = useState(preferred || '')
  const [name, setName] = useState('')
  const [selected, setSelected] = useState([])
  const [separate, setSeparate] = useState(false)
  const [shared, setShared] = useState(() => ({ ...DEFAULT_FOREST }))
  const [individual, setIndividual] = useState({})
  const [confirmed, setConfirmed] = useState(false)
  const [message, setMessage] = useState('')
  const [formError, setFormError] = useState('')
  const [retry, setRetry] = useState(false)
  const dataset = state?.datasets.find(item => item.id === datasetId)
  const editableModels = selected.length ? selected : Object.keys(titles)
  const canSubmit = Boolean(dataset && selected.length)

  function edit(change) {
    change()
    setConfirmed(false)
    setMessage('')
    setFormError('')
  }
  function toggleSeparate(value) {
    if (value) setIndividual(previous => Object.fromEntries(Object.keys(titles).map(key => [key, previous[key] || { ...shared }])))
    setSeparate(value)
  }
  function resetDefaults() {
    edit(() => {
      if (separate) setIndividual(previous => ({
        ...previous, ...Object.fromEntries(editableModels.map(key => [key, { ...DEFAULT_FOREST }])),
      }))
      else setShared({ ...DEFAULT_FOREST })
    })
  }
  function restore(config, fromHistory = false) {
    const models = Object.entries(config.models)
    const entries = models.map(([key, model]) => [key, forestFields(fromHistory ? model.params : model, model.param_types)])
    edit(() => {
      setDatasetId(config.normalization_id)
      setName(config.name)
      setSelected(entries.map(([key]) => key))
      setSeparate(entries.some(([, fields]) => JSON.stringify(fields) !== JSON.stringify(entries[0][1])))
      setShared(entries[0][1])
      setIndividual(Object.fromEntries(entries))
      setRetry(fromHistory)
    })
  }
  async function submit(action) {
    setMessage('')
    setFormError('')
    try {
      if (!dataset || !selected.length || !name.trim()) throw new Error('Hãy chọn bộ dữ liệu, ít nhất một độ phân giải và nhập tên thí nghiệm.')
      const config = {
        name: name.trim(), normalization_id: dataset.id,
        models: Object.fromEntries(selected.map(key => [key, forestPayload(separate ? individual[key] ?? shared : shared)])),
      }
      if (action === 'train' && !confirmed) throw new Error('Hãy xác nhận cấu hình trước khi huấn luyện.')
      const data = await request(api => {
        if (action === 'save') return api.saveConfig(config)
        if (action === 'validate') return api.validate(config)
        return api.train(config)
      }, action === 'train')
      if (!data) return
      if (action === 'train') setConfirmed(false)
      else setMessage(action === 'save' ? 'Đã lưu cấu hình.' : 'Cấu hình hợp lệ.')
    } catch (error) { setFormError(error.message) }
  }

  if (!state) return <>
    <MayflyWorkflowNav />
    <p role={error ? 'alert' : 'status'}>{error || 'Đang tải bộ dữ liệu đã lưu…'}</p>
  </>
  const confirmedRun = run?.confirmed ? run : state.history.find(item => item.confirmed)
  return <>
    <MayflyWorkflowNav experimentId={confirmedRun?.id} />
    <section className="mayfly-assessment__card">
      <h2>Dữ liệu đã chuẩn hóa</h2>
      {!state.datasets.length && <p>Chưa có kết quả chuẩn hóa đã lưu cho nhóm này.</p>}
      <div className="mayfly-temporal__filters">
        <label>Phiên bản dữ liệu<select value={dataset?.id || ''} disabled={busy} onChange={event => edit(() => {
          setDatasetId(event.target.value)
          setSelected([])
          setRetry(false)
        })}>
          <option value="">Chọn kết quả chuẩn hóa đã lưu</option>
          {state.datasets.map(item => <option key={item.id} value={item.id}>Detector {item.detector} · {item.id}</option>)}
        </select></label>
      </div>
      {dataset && <Table headers={['Mô hình', 'Độ phân giải', 'Mẫu Train', 'Mẫu Test', 'Đặc trưng', 'Input Steps', 'Input History', 'Forecast Horizon', 'Target']}
        rows={dataset.models.map(item => [item.model, resolutions[item.resolution], format(item.train), format(item.test),
          item.features, item.steps, item.history_minutes + ' phút', item.horizon_minutes + ' phút', 'Volume · Detector ' + dataset.detector])} />}
    </section>
    <section className="mayfly-assessment__card">
      <h2>Cấu hình thí nghiệm</h2>
      <fieldset disabled={busy}>
        <div className="mayfly-temporal__filters">
          <label>Tên thí nghiệm<input value={name} maxLength={120} onChange={event => edit(() => setName(event.target.value))} /></label>
          <label>Kiểu cấu hình<select value={separate ? 'separate' : 'shared'} onChange={event => edit(() => toggleSeparate(event.target.value === 'separate'))}>
            <option value="shared">Dùng chung</option><option value="separate">Riêng từng mô hình</option>
          </select></label>
        </div>
        <div className="mayfly-temporal__pagination">
          {dataset?.models.map(item => <label key={item.id}><input type="checkbox" checked={selected.includes(item.id)}
            onChange={event => edit(() => setSelected(previous => event.target.checked ? [...previous, item.id] : previous.filter(key => key !== item.id)))} />
            {' '}{item.model}</label>)}
        </div>
        <div className="mayfly-temporal__pagination">
          <button className="sci-action-chip" onClick={resetDefaults}>Khôi phục cấu hình mặc định</button>
          <button className="sci-action-chip" disabled={!dataset} onClick={async () => {
            const config = await request(api => api.loadConfig(dataset.id))
            if (config) restore(config)
            else if (config === null) setMessage('Chưa có cấu hình đã lưu cho bộ dữ liệu này.')
          }}>Nạp cấu hình đã lưu</button>
        </div>
        {separate ? editableModels.map(key => <ParameterEditor key={key} label={titles[key]}
          fields={individual[key] ?? shared} update={(name, value) => edit(() => setIndividual(previous => ({
            ...previous, [key]: { ...(previous[key] ?? shared), [name]: value },
          })))} />) : <ParameterEditor label="Cấu hình dùng chung" fields={shared}
            update={(name, value) => edit(() => setShared(previous => ({ ...previous, [name]: value })))} />}
        {!canSubmit && <p>Chọn bộ dữ liệu và ít nhất một mô hình để kiểm tra, lưu hoặc huấn luyện.</p>}
        <div className="mayfly-temporal__pagination">
          <button className="sci-action-chip" disabled={!canSubmit} onClick={() => submit('validate')}>Kiểm tra cấu hình</button>
          <button className="sci-action-chip" disabled={!canSubmit} onClick={() => submit('save')}>Lưu cấu hình</button>
          <label><input type="checkbox" disabled={!canSubmit} checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> Tôi xác nhận cấu hình đã chọn</label>
          <button className="sci-training-button" disabled={!canSubmit || !confirmed || active} onClick={() => submit('train')}>{retry ? 'Huấn luyện lại' : 'Huấn luyện'}</button>
        </div>
      </fieldset>
      {(error || formError) && <p role="alert">{formError || error}</p>}
      {message && <p role="status">{message}</p>}
    </section>
    <section className="mayfly-assessment__card">
      <h2>Lịch sử huấn luyện</h2>
      <div className="mayfly-temporal__filters"><label>Thí nghiệm<select value={run?.id || ''} disabled={busy || isForestActive(run)}
        onChange={event => setRun(state.history.find(item => item.id === event.target.value) || null)}>
        <option value="">Chọn thí nghiệm</option>
        {state.history.map(item => <option key={item.id} value={item.id}>{item.name} · {timestamp(item.created_at)} · {labels[item.status]}</option>)}
      </select></label></div>
    </section>
    {run && <Results groupId={groupId} run={run} request={request} busy={busy} reload={item => restore(item, true)} />}
  </>
}

export default function MayflyForestPage() {
  const { groupId } = useParams()
  const [params] = useSearchParams()
  const { groups, error, isLoading } = useApprovedGroups()
  const allowed = groups.some(group => group.group_id === groupId && isMayflyAssessmentGroup(group))
  return <div className="sci-page sci-training-page mayfly-assessment mayfly-temporal mayfly-normalization mayfly-forest">
    <ScientistBackLink to={'/scientist/datasets/groups/' + groupId + '/mayfly-normalization?' + params.toString()}>
      Tiền xử lý và chuẩn hóa dữ liệu
    </ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Trees size={26} /></div>
      <div className="sci-training-hero__text"><h1>Cấu hình và huấn luyện Random Forest</h1>
        <p>MnDOT Mayfly · Chỉ huấn luyện trên tập Train theo cấu hình bạn xác nhận.</p></div>
    </header>
    {isLoading ? <p role="status">Đang kiểm tra quyền…</p> : allowed && !error
      ? <ForestWorkspace key={groupId} groupId={groupId} preferred={params.get('run')} preferredExperiment={params.get('experiment')} />
      : <p role="alert">{error || 'Không có quyền truy cập nhóm Mayfly.'}</p>}
  </div>
}
