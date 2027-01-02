import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import { ArrowRight, Check, Clock3, FlaskConical, LoaderCircle, RefreshCw, Scissors } from 'lucide-react'
import { useApprovedDatasets, useApprovedGroups, useGroupDatasets, useGroupSessionMetadata } from '../../../hooks/useScientistData'
import { useScienceTraining } from '../../../hooks/useScienceWorkflow'
import { ChronologicalSplitTable } from '../components/TrainingTimeTables'
import ScientistBackLink from '../components/ScientistBackLink'
import ValidationStudyPanel from '../components/ValidationStudyPanel'
import MayflyAssessment from '../components/MayflyAssessment'
import TrainingTrafficFeatures from '../components/TrainingTrafficFeatures'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'

const RUNNING_STATUSES = ['PROCESSING', 'PENDING', 'QUEUED', 'RUNNING']

function getStepState(result, ready) {
  if (result?.status === 'COMPLETED') return 'complete'
  if (result?.status === 'PARTIAL_SUCCESS') return 'partial'
  if (result && RUNNING_STATUSES.includes(result.status)) return 'processing'
  if (result?.status === 'FAILED') return 'failed'
  return ready ? 'ready' : 'waiting'
}

const STATE_LABELS = {
  partial: 'Hoàn tất một phần',
  complete: 'Hoàn tất', processing: 'Đang xử lý', failed: 'Cần kiểm tra',
  ready: 'Sẵn sàng', waiting: 'Chưa mở',
}

function TrainingStep({ number, icon: Icon, title, description, state, headerActions, compact = false, children }) {
  const statusBadge = <span className={`sci-training-status sci-training-status--${state}`}>
    {state === 'processing' ? <LoaderCircle size={14} className="sci-training-spin" /> : state === 'waiting' ? <Clock3 size={14} /> : state === 'complete' ? <Check size={14} /> : null}
    {STATE_LABELS[state]}
  </span>
  return <section className={`sci-training-step sci-training-step--${state}${compact ? ' sci-training-step--compact' : ''}`}>
    <div className="sci-training-step__marker" aria-hidden="true">
      {state === 'complete' ? <Check size={21} /> : <Icon size={21} />}
    </div>
    <div className="sci-training-step__content">
      <div className="sci-training-step__heading">
        <div><span className="sci-training-step__eyebrow">BƯỚC {number}</span><h2>{title}</h2></div>
        {headerActions ? <div className="sci-training-step__heading-controls">{statusBadge}{headerActions}</div> : statusBadge}
      </div>
      {description && <p className="sci-training-step__description">{description}</p>}
      {children && <div className="sci-training-step__body">{children}</div>}
    </div>
  </section>
}

export default function ScientistTrainingPage({ trainingMode = 'preparation' }) {
  const { groupId, datasetId, fileId } = useParams()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const selectedSessionId = searchParams.get('sessionId') || ''
  const preparationPath = groupId
    ? `/scientist/datasets/groups/${groupId}/train`
    : `/scientist/datasets/${datasetId}/files/${fileId}/train`
  const sessionQuery = selectedSessionId ? `?sessionId=${encodeURIComponent(selectedSessionId)}` : ''
  const isPreparation = trainingMode === 'preparation'
  const { groups, isLoading: groupsLoading, error: groupsError, reload: reloadGroups } = useApprovedGroups()
  const { datasets, isLoading: datasetsLoading, error: datasetsError, reload: reloadDatasets } = useApprovedDatasets()
  const dataset = datasets.find((item) => item.dataset_id === datasetId && item.file_id === fileId)
  const activeGroupId = groupId || dataset?.group_id
  const group = groups.find((item) => item.group_id === activeGroupId)
  const showMayflyAssessment = Boolean(group && (
    dataset ? dataset.dataset_code === 'MNDOT_MAYFLY_I94_WB_201604' : isMayflyAssessmentGroup(group)
  ))
  const { datasets: groupDatasets, isLoading: groupDatasetsLoading, error: groupDatasetsError } = useGroupDatasets(showMayflyAssessment ? undefined : activeGroupId)
  const featureDataset = groupId ? groupDatasets[0] : dataset
  const sessionsById = useGroupSessionMetadata(groupDatasets)
  const { workflow, busy, error, loadError, isLoadingWorkflow, reloadWorkflow, createSplit } = useScienceTraining(showMayflyAssessment ? undefined : group?.group_id)
  const { aggregation, features, split, experiment } = workflow
  const incomingPreset = location.state?.validationPreset
  const validationPreset = incomingPreset?.groupId === activeGroupId
    && incomingPreset?.featureGenerationId === features?.feature_generation_id ? incomingPreset : null
  const aggregationState = getStepState(aggregation, true)
  const featuresState = getStepState(features, aggregationState === 'complete')
  const splitState = getStepState(split?.train_ratio_requested === 0.75 && split?.split_strategy === 'DAY_BASED' ? split : null, featuresState === 'complete')
  const experimentState = getStepState(experiment, splitState === 'complete')
  const completedSteps = [aggregationState, featuresState, splitState, experimentState].filter((state) => state === 'complete').length
  const loading = groupsLoading || (!groupId && datasetsLoading)

  if (showMayflyAssessment) return <MayflyAssessment groupName={group.group_name} />

  return <div className="sci-page sci-training-page">
    <ScientistBackLink to={isPreparation ? '/scientist/datasets' : `${preparationPath}${sessionQuery}`}>{isPreparation ? 'Tất cả batch' : 'Quay lại chuẩn bị dữ liệu'}</ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><FlaskConical size={27} /></div>
      <div className="sci-training-hero__text">
        <span className="sci-training-hero__eyebrow">DATA SCIENCE WORKFLOW</span>
        <h1>{isPreparation ? 'Huấn luyện mô hình' : trainingMode === 'validation' ? 'Train / Validation / Test' : 'Test/train'}</h1>
        <p>{group?.group_name || 'Batch'} · {isPreparation ? 'Xây dựng đặc trưng giao thông và chọn luồng đánh giá' : 'Sử dụng đặc trưng đã chuẩn bị để huấn luyện và đánh giá Random Forest'}</p>
      </div>
      {group && !isPreparation && <div className="sci-training-hero__progress"><strong>{trainingMode === 'validation' ? '3 tập' : `${completedSteps}/4`}</strong><span>{trainingMode === 'validation' ? 'Train · Validation · Test' : 'bước hoàn tất'}</span></div>}
    </header>

    {loading && <div className="sci-state"><div className="sci-spinner" /> Đang tải batch…</div>}
    {(groupsError || (!groupId && datasetsError)) && <div role="alert" className="sci-state sci-state--error">
      <div>{groupsError || datasetsError}</div>
      <button type="button" className="sci-training-button sci-training-button--secondary sci-training-load-retry" onClick={groupsError ? reloadGroups : reloadDatasets}>
        <RefreshCw size={15} /> Thử lại
      </button>
    </div>}
    {!loading && !groupsError && (!groupId ? !datasetsError : true) && !group && <div role="alert" className="sci-state sci-state--error">Bạn không có quyền truy cập batch này.</div>}
    {error && <div role="alert" className="sci-training-alert">{error}</div>}
    {group && isLoadingWorkflow && <div className="sci-state"><div className="sci-spinner" /> Đang tải Traffic Flow đã lưu…</div>}
    {group && loadError && <div role="alert" className="sci-state sci-state--error">{loadError} <button type="button" className="sci-training-button sci-training-button--secondary" onClick={reloadWorkflow}><RefreshCw size={15} /> Thử lại</button></div>}

    {group && !isLoadingWorkflow && !loadError && <div className="sci-training-content">
      {isPreparation && groupId && groupDatasetsLoading &&
        <p role="status">Đang tải dữ liệu xây dựng đặc trưng giao thông…</p>}
      {isPreparation && groupId && groupDatasetsError && <p role="alert">{groupDatasetsError}</p>}
      {isPreparation && featureDataset && !groupDatasetsError &&
        <TrainingTrafficFeatures key={featureDataset.file_id} datasetId={featureDataset.dataset_id} fileId={featureDataset.file_id} />}

      {trainingMode === 'validation' && (featuresState === 'complete'
        ? <ValidationStudyPanel key={features.feature_generation_id} featureGenerationId={features.feature_generation_id}
          groupId={activeGroupId} referencePath={`${preparationPath}/reference${sessionQuery}`} />
        : <p className="sci-training-hint">Hoàn tất tạo lag features để chia Train / Validation / Test.</p>)}

      {trainingMode === 'reference' && <><TrainingStep number={3} icon={Scissors} title="Chia dữ liệu train/test" description={splitState === 'complete' ? null : 'Chia dữ liệu theo ngày với tỷ lệ 75/25, tương ứng Train + Validation và Test.'} state={splitState} compact headerActions={<div className="sci-training-step__actions">
        {split && <><span className="sci-training-step__metric">Train <b>{split.train_sample_count ?? '—'}</b> · Test <b>{split.test_sample_count ?? '—'}</b> mẫu</span>
          <span className={`sci-training-step__metric${split.leakage_check?.has_leakage ? ' sci-training-step__metric--warning' : ''}`}>
            Rò rỉ: <b>{split.leakage_check?.has_leakage ? 'Có' : 'Không'}</b>
          </span></>}
        {splitState !== 'processing' && <button type="button" className={`sci-training-button${split ? ' sci-training-button--secondary' : ''}`} disabled={busy || featuresState !== 'complete'} onClick={createSplit}><Scissors size={16} /> {split ? 'Chia lại' : 'Chia dữ liệu 75/25'}</button>}
          {featuresState !== 'complete' && <span className="sci-training-hint">Hoàn tất bước 2 để tiếp tục</span>}
        </div>}>
        {splitState === 'complete' && <ChronologicalSplitTable split={split} datasets={groupDatasets} sessionsById={sessionsById} />}
      </TrainingStep>

      <div className={`sci-training-experiments-cta${validationPreset ? ' sci-training-experiments-cta--preset' : ''}`}>
        <span className="sci-training-experiments-cta__marker" aria-hidden="true"><FlaskConical size={20} /></span>
        {validationPreset ? <div className="sci-training-experiments-cta__copy" role="status">
          <span className="sci-training-experiments-cta__label">BƯỚC 4 · CẤU HÌNH TỪ VALIDATION</span>
          <h3>Cấu hình C{validationPreset.candidateIndex + 1} đã sẵn sàng</h3>
          <p>Mở thí nghiệm để kiểm tra các tham số đã điền sẵn trước khi chạy.</p>
        </div> : <span className="sci-training-experiments-cta__label">BƯỚC 4</span>}
        {splitState === 'complete' && split?.split_id
          ? <Link className="sci-training-button" to={`/scientist/experiments/groups/${activeGroupId}/new?split_id=${encodeURIComponent(split.split_id)}`}
            state={{ validationPreset }}>
            Thí nghiệm <ArrowRight size={16} />
          </Link>
          : <><span className="sci-training-hint">Hoàn tất bước chia Train/Test để cấu hình thí nghiệm</span>
            <button type="button" className="sci-training-button" disabled>Thí nghiệm <ArrowRight size={16} /></button></>}
      </div></>}
    </div>}
  </div>
}
