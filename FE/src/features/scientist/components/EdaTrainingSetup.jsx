import { ArrowRight, FlaskConical } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useEdaTrainingSplit } from '../../../hooks/useEdaTrainingSplit'
import './ValidationStudyPanel.css'
import './FeatureDateSplit.css'

const MODELS = [
  ['RANDOM_FOREST', 'Random Forest (RF)', 'Kết hợp nhiều cây quyết định'],
  [null, 'SVR', 'Hồi quy vector hỗ trợ'],
  ['XGBOOST', 'XGBoost', 'Kết hợp các cây để cải thiện sai số qua từng vòng'],
  ['LIGHTGBM', 'LightGBM', 'Huấn luyện nhanh, phù hợp dữ liệu dạng bảng'],
]

export default function EdaTrainingSetup({ api, jobId, validationPath, returnTo, previousSplit, number }) {
  const { train, validation, test, setTrain, setValidation, split, busy, error, prepare } =
    useEdaTrainingSplit(api, jobId, previousSplit)
  const confirmed = split?.train === train && split?.validation === validation

  return <section className="validation-panel feature-date-split">
    <header className="validation-heading"><div>
      <h2><FlaskConical size={22} /> Thiết lập thí nghiệm</h2>
      <p>Chia các mẫu Lag đã lưu theo thứ tự ngày ghi hình, không xáo trộn, rồi chọn mô hình.</p>
    </div></header>
    <form onSubmit={prepare} className="validation-setup">
      <div className="validation-fields">
        <label>Nhóm dữ liệu<input readOnly value="Theo ngày" /></label>
        <label>Train (%)<input type="number" min="1" max="98" required disabled={busy} value={train} onChange={(event) => setTrain(Number(event.target.value))} /></label>
        <label>Validation (%)<input type="number" min="1" max="98" required disabled={busy} value={validation} onChange={(event) => setValidation(Number(event.target.value))} /></label>
        <label>Test (%)<input readOnly value={test} /></label>
      </div>
      <button type="submit" className="sci-training-button" disabled={busy || train <= 0 || validation <= 0 || test <= 0}>
        {busy ? 'Đang chia dữ liệu…' : 'Chia Train / Validation / Test'}
      </button>
    </form>
    {error && <p role="alert" className="sci-training-alert">{error}</p>}
    {confirmed && <>
      <div className="validation-partitions">
        {Object.entries(split.partitions).map(([key, partition]) => <article key={key} data-partition={key}>
          <h3>{({ train: 'Train', validation: 'Validation', test: 'Test' })[key]}</h3>
          <span>{number(partition.sample_count)} mẫu · {number(partition.session_count)} phiên</span>
          <p>{partition.recording_dates.map((date) => date.split('-').reverse().join('/')).join(' · ')}</p>
        </article>)}
      </div>
      <h3>Chọn mô hình</h3>
      <div className="eda-training-models">
        {MODELS.map(([model, name, description]) => <article key={name}>
          <h4>{name}</h4><p>{description}</p>
          {model ? <Link className="sci-training-button" to={model === 'RANDOM_FOREST' ? validationPath : `${validationPath}?model=${model}`} state={{ edaTrainingSplit: split, from: returnTo }}>
            Đánh giá trên Validation <ArrowRight size={16} />
          </Link> : <span className="validation-note">Chưa hỗ trợ huấn luyện</span>}
        </article>)}
      </div>
    </>}
  </section>
}
