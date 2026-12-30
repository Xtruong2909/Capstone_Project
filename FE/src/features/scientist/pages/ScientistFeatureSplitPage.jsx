import { useEffect, useMemo } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import { useLanguage } from '../../../hooks/useLanguage'
import { featureEdaService } from '../../../services/featureEdaService'
import FeatureDateSplit from '../components/FeatureDateSplit'
import EdaTrainingSetup from '../components/EdaTrainingSetup'
import LagPearsonAnalysis from '../components/LagPearsonAnalysis'
import ValidationStudyPanel from '../components/ValidationStudyPanel'
import { validationModels } from '../utils/validationModels'

export default function ScientistFeatureSplitPage({ training = false, validation = false }) {
  const { datasetId, fileId, jobId } = useParams()
  const { state } = useLocation()
  const [query] = useSearchParams()
  const requestedModel = query.get('model')
  const model = Object.hasOwn(validationModels, requestedModel) ? requestedModel : 'RANDOM_FOREST'
  const { language } = useLanguage()
  const api = useMemo(() => featureEdaService(datasetId, fileId), [datasetId, fileId])
  const formatter = new Intl.NumberFormat(language === 'vi' ? 'vi-VN' : 'en-US')
  const returnTo = state?.from ?? `/scientist/datasets/${datasetId}/files/${fileId}/eda?feature=results`
  const trainingPath = `/scientist/datasets/${datasetId}/files/${fileId}/feature-splits/${jobId}/training`
  const prepared = state?.edaTrainingSplit

  useEffect(() => { window.scrollTo({ top: 0, behavior: 'instant' }) }, [jobId, training, validation])

  const text = (en, vi) => language === 'vi' ? vi : en
  const number = (value) => formatter.format(value)
  if (validation) return <div className="sci-page sci-training-page">
    <Link className="btn-secondary" to={trainingPath} state={{ from: returnTo, edaTrainingSplit: prepared }}>
      Quay lại chia dữ liệu
    </Link>
    {prepared ? <ValidationStudyPanel key={`${prepared.feature_generation_id}:${model}`} model={model}
      featureGenerationId={prepared.feature_generation_id} preparedSplit={prepared} finalTestPath={`${trainingPath}/train-test`} />
      : <p role="status">Hãy chia dữ liệu trước khi chạy Validation.</p>}
  </div>

  return <>
    <Link className="btn-secondary" to={returnTo}>{text('Back to step 6', 'Quay lại bước 6')}</Link>
    {training ? <EdaTrainingSetup key={jobId} api={api} jobId={jobId} validationPath={`${trainingPath}/validation`}
      returnTo={returnTo} previousSplit={prepared} number={number} />
      : <><FeatureDateSplit api={api} jobId={jobId} text={text} number={number} />
        <LagPearsonAnalysis api={api} jobId={jobId} text={text} number={number} /></>}
  </>
}
