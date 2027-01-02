import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTrafficModelConfiguration } from '../../../hooks/useTrafficModelConfiguration'
import { duration, number } from './TrafficLagSampleDetail'

const BASELINES = { ha: 'Historical Average (HA)', per: 'Persistence (PER)' }
const ML = { rf: 'Random Forest (RF)', xgb: 'XGBoost (XGB)', lgbm: 'LightGBM (LGBM)' }
const MODELS = { ...BASELINES, ...ML }
const RESOLUTIONS = { 30: 'A1 — 30 giây', 60: 'A2 — 1 phút', 120: 'A3 — 2 phút' }
const PREPROCESSING = { none: 'Không chuẩn hóa', minmax: 'Min-Max Scaling', standard: 'Standard Scaling' }

function Table({ headings, children }) {
  return <div className="sci-table-wrap sci-fixed-results"><table className="sci-table">
    <thead><tr>{headings.map(heading => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
    <tbody>{children}</tbody>
  </table></div>
}

function Switcher({ options, selected, choose, label }) {
  return <div className="sci-fixed-filter__options" role="group" aria-label={label}>
    {Object.entries(options).map(([id, name]) => <button key={id} type="button" aria-pressed={id === selected}
      onClick={() => choose(id)}>{name}</button>)}
  </div>
}

export default function ScientistTrafficModelConfiguration({ datasetId, fileId, jobId, targetId, splitId, method }) {
  const [query] = useSearchParams()
  const queryFor = stage => `?${new URLSearchParams({ ...Object.fromEntries(query), stage })}`
  const [model, setModel] = useState('rf')
  const { source, result, busy, error, valid, hasInvalidField, models, forms, run, toggle, changeParameter } =
    useTrafficModelConfiguration(datasetId, fileId, jobId, targetId, splitId, method)
  const config = source?.config
  const selectedModel = result?.rows.find(row => row.model === model)
  const hasMl = models.some(key => key in ML)
  const experiments = config ? models.reduce((total, key) => total + config.horizons.length *
    (key in ML ? config.inputs.length : 1), 0) : 0

  return <section className="admin-card"><div className="sci-card-body sci-temporal-config">
    <Link to={queryFor('preprocess')}>Quay lại tiền xử lý</Link>
    {!targetId || !splitId ? <p role="status">Hãy lưu bộ tiền xử lý trước khi cấu hình mô hình.</p> : null}
    {busy && <p role="status">Đang xử lý…</p>}
    {error && <p role="alert" className="sci-state sci-state--error">{error}</p>}
    {config && <>
      <h2>Thiết lập thực nghiệm</h2>
      <p>{config.dataset_label ?? 'pNEUMA'} ? · Fixed Input Steps ({config.input_steps} bước) · Target Window {duration(config.window)}</p>
      <p>Forecast Horizon: {config.horizons.map(duration).join(', ')} · Expanding Window · {PREPROCESSING[source.preprocessing]}</p>
      <Table headings={['Input Resolution', 'Input History']}>
        {config.inputs.map(row => <tr key={row.resolution}><td>{RESOLUTIONS[row.resolution]}</td><td>{duration(row.input_history)}</td></tr>)}
      </Table>

      <h3>Lựa chọn mô hình</h3>
      {Object.entries({ Baseline: BASELINES, 'Machine Learning': ML }).map(([group, options]) =>
        <fieldset key={group} disabled={busy} className="sci-target-config">
          <legend>{group}</legend>
          <div className="validation-actions">
            {Object.entries(options).map(([key, name]) => <label key={key}>
              <input type="checkbox" checked={models.includes(key)} onChange={() => toggle(key)} /> {name}
            </label>)}
          </div>
        </fieldset>)}

      <h3>Không gian siêu tham số</h3>
      <Switcher options={ML} selected={model} choose={setModel} label="Mô hình học máy" />
      <p>Mỗi ô điền sẵn một giá trị. Để thử thêm giá trị, phân cách bằng dấu phẩy. Với Random Forest, <code>max_features</code> dùng <code>1.0</code> cho 100% và <code>1</code> cho một đặc trưng.</p>
      <Table headings={['Tham số', 'Ý nghĩa', 'Giá trị']}>
        {Object.entries(source.parameters[model]).map(([name, field]) => <tr key={name}>
          <th scope="row">{name}</th><td>{field.description}</td>
          <td><input className="admin-input" aria-label={`${ML[model]} · ${name}`} value={forms[model]?.[name] ?? ''}
            disabled={busy} onChange={event => changeParameter(model, name, event.target.value)} /></td>
        </tr>)}
      </Table>
      {hasInvalidField && <p role="alert">Không để trống siêu tham số hoặc để dấu phẩy thừa.</p>}
      {selectedModel && <p>{number.format(selectedModel.valid)} tổ hợp hợp lệ · {number.format(selectedModel.excluded)} tổ hợp bị loại.</p>}

      <h3>Tổng quan thực nghiệm</h3>
      <p>{number.format(experiments)} thực nghiệm được chọn.</p>
      <div className="sci-temporal-config__actions">
        <button className="btn-secondary" type="button" disabled={!valid || busy} onClick={() => run('validate')}>Kiểm tra cấu hình</button>
        <button className="sci-training-button" type="button" disabled={!result || result.errors.length > 0 || result.saved || busy}
          onClick={() => run('save')}>{result?.saved ? 'Đã lưu cấu hình' : 'Lưu cấu hình'}</button>
      </div>
      {result && <>
        <Table headings={['Mô hình', 'Input Resolution', 'Horizon', 'Thực nghiệm', 'Tổ hợp hợp lệ', 'Lượt thử', 'Lượt fit dự kiến']}>
          {result.rows.map(row => <tr key={row.model}>
            <td>{MODELS[row.model]}</td><td>{row.resolutions ?? 'Không phụ thuộc'}</td><td>{row.horizons}</td>
            <td>{row.experiments}</td><td>{row.valid ?? '—'}</td><td>{row.trials ?? '—'}</td><td>{row.fits ? number.format(row.fits) : '—'}</td>
          </tr>)}
        </Table>
        <p>{number.format(result.total_fits)} lượt fit để hiệu chỉnh · {number.format(result.final_models)} mô hình học máy huấn luyện cuối.</p>
        {result.errors.length > 0 && <ul role="alert">{result.errors.map(item => <li key={item}>{item}</li>)}</ul>}
        {result.saved && hasMl && <div>
          <Link className="sci-training-button" to={`${queryFor('tuning')}&model_config=${result.id}`}>Hiệu chỉnh siêu tham số</Link>
        </div>}
      </>}
    </>}
  </div></section>
}
