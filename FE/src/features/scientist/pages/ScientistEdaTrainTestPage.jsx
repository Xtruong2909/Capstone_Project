import { ArrowRight, FlaskConical, Play, SlidersHorizontal } from 'lucide-react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { useGroupDatasets, useGroupSessionMetadata } from '../../../hooks/useScientistData'
import { useValidationFinalTest } from '../../../hooks/useValidationFinalTest'
import ScientistBackLink from '../components/ScientistBackLink'
import { ChronologicalSplitTable } from '../components/TrainingTimeTables'
import { validationModels } from '../utils/validationModels'

const RF_FIELDS = [
  ['n_estimators', 'Số cây (n_estimators)'], ['max_depth', 'Độ sâu tối đa (max_depth)'],
  ['min_samples_leaf', 'Số mẫu tối thiểu ở nút lá'], ['min_samples_split', 'Số mẫu tối thiểu để chia nhánh'],
  ['random_state', 'Hạt giống ngẫu nhiên'], ['max_features', 'Đặc trưng xét khi chia nhánh'],
]

export default function ScientistEdaTrainTestPage({ setup = false }) {
  const { datasetId, fileId, jobId, studyId } = useParams()
  const { state } = useLocation()
  const navigate = useNavigate()
  const { study, busy, error, runTest } = useValidationFinalTest(studyId)
  const trainingPath = `/scientist/datasets/${datasetId}/files/${fileId}/feature-splits/${jobId}/training`
  const testPath = `${trainingPath}/train-test/${studyId}`
  const groupId = state?.edaTrainingSplit?.group_id
    ?? state?.from?.match(/^\/scientist\/datasets\/groups\/([^/?]+)\/eda/)?.[1]
  const { datasets } = useGroupDatasets(!setup ? groupId : null)
  const sessionsById = useGroupSessionMetadata(datasets)
  const result = study?.result
  const model = study?.protocol.model ?? 'RANDOM_FOREST'
  const definition = validationModels[model]
  const fields = model !== 'RANDOM_FOREST' ? [...definition.fields, ['random_state', 'Hạt giống ngẫu nhiên']] : RF_FIELDS
  const candidate = result ? `C${result.selected_candidate_index + 1}` : ''
  const detailPath = (run) => run.group_id
    ? `/scientist/experiments/groups/${run.group_id}/${run.experiment_id}`
    : `/scientist/experiments/${datasetId}/${run.experiment_id}`

  async function submit(event) {
    event.preventDefault()
    const completed = await runTest()
    if (completed?.status === 'COMPLETED' && completed.result?.experiment_id) {
      navigate(detailPath(completed.result))
    }
  }

  const partitions = study?.protocol.partitions
  const split = partitions && {
    train_ratio_requested: study.protocol.train_ratio + study.protocol.validation_ratio,
    train_sessions: [...partitions.train.sessions, ...partitions.validation.sessions],
    test_sessions: partitions.test.sessions,
  }
  const canRun = study?.status === 'SELECTED'
  const hasResult = study?.status === 'COMPLETED' && result?.experiment_id
  return <div className="sci-page sci-experiment-setup">
    <ScientistBackLink to={setup ? testPath : `${trainingPath}/validation?model=${model}`}
      state={{ ...state, selectedValidationStudyId: studyId }}>
      {setup ? 'Quay lại Train/Test' : 'Quay lại Validation'}
    </ScientistBackLink>
    <header className="sci-experiment-setup__hero">
      <span className="sci-experiment-setup__icon"><FlaskConical size={26} /></span>
      <div><h1>{setup ? 'Cấu hình thí nghiệm' : 'Train/Test'}</h1>
        <p>Dùng Train + Validation để huấn luyện lại cấu hình {definition.label} đã chốt.</p></div>
    </header>
    {!study && !error && <p role="status">Đang tải thí nghiệm…</p>}
    {error && <p role="alert" className="sci-training-alert">{error}</p>}
    {study && !result && <p role="alert">Hãy chốt cấu hình tốt nhất trên Validation trước.</p>}
    {study && result && <>
      {!setup && <section className="sci-experiment-setup__card">
        <ChronologicalSplitTable split={split} datasets={datasets} sessionsById={sessionsById}
          trainLabel="Train + Validation" />
      </section>}
      <form className="sci-experiment-setup__card" onSubmit={submit}>
        <div className="sci-experiment-setup__section-heading"><SlidersHorizontal size={19} /><div>
          <h2>{setup ? `Cấu hình ${definition.label}` : `Cấu hình ${candidate} đã sẵn sàng`}</h2>
          <p>Đã chốt {candidate} từ Validation. Không cần nhập lại siêu tham số.</p>
        </div></div>
        <div className="sci-experiment-setup__summary">
          <span><small>Train + Validation</small><strong>{partitions.train.sample_count + partitions.validation.sample_count} mẫu</strong></span>
          <span><small>Test</small><strong>{partitions.test.sample_count} mẫu</strong></span>
        </div>
        {setup && <><div className="sci-experiment-setup__fields">
          {fields.map(([key, label]) => <label key={key}>{label}
            <input readOnly value={result.hyperparameters[key] ?? 'Không giới hạn'} /></label>)}
        </div>{model === 'RANDOM_FOREST' && <p>Bootstrap: {result.hyperparameters.bootstrap ? 'Có' : 'Không'}</p>}</>}
        {result.error && <p role="alert">{result.error}</p>}
        {study.status === 'FINALIZING' && <p role="status">Đang huấn luyện lại và đánh giá Test…</p>}
        <div className="sci-experiment-setup__footer">
          {hasResult ? <Link className="sci-training-button" to={detailPath(result)}>Xem kết quả chi tiết <ArrowRight size={16} /></Link>
            : setup && canRun ? <button type="submit" className="sci-training-button" disabled={busy}>
              <Play size={16} />{busy ? 'Đang chạy thí nghiệm…' : 'Tạo và chạy thí nghiệm'}
            </button> : !setup && canRun && <Link className="sci-training-button" to={`${testPath}/setup`} state={state}>
              Thí nghiệm <ArrowRight size={16} />
            </Link>}
        </div>
      </form>
    </>}
  </div>
}
