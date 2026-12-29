import { useEffect, useMemo } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { useLanguage } from '../../../hooks/useLanguage'
import { featureEdaService } from '../../../services/featureEdaService'
import FeatureDateSplit from '../components/FeatureDateSplit'
import LagPearsonAnalysis from '../components/LagPearsonAnalysis'

export default function ScientistFeatureSplitPage() {
  const { datasetId, fileId, jobId } = useParams()
  const { state } = useLocation()
  const navigate = useNavigate()
  const { language } = useLanguage()
  const api = useMemo(() => featureEdaService(datasetId, fileId), [datasetId, fileId])
  const formatter = new Intl.NumberFormat(language === 'vi' ? 'vi-VN' : 'en-US')
  const returnTo = state?.from ?? `/scientist/datasets/${datasetId}/files/${fileId}/eda?feature=results`

  useEffect(() => { window.scrollTo({ top: 0, behavior: 'instant' }) }, [jobId])

  const text = (en, vi) => language === 'vi' ? vi : en
  const number = (value) => formatter.format(value)
  return <>
    <FeatureDateSplit api={api} jobId={jobId} onBack={() => navigate(returnTo)} text={text} number={number} />
    <LagPearsonAnalysis api={api} jobId={jobId} text={text} number={number} />
  </>
}
