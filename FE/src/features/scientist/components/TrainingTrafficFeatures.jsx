import { useEffect, useRef } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { useLanguage } from '../../../hooks/useLanguage'
import { useScientistEda } from '../../../hooks/useScientistEda'
import ScientistFeaturePanel from '../pages/ScientistFeaturePanel'
import '../pages/ScientistEdaPage.css'

export default function TrainingTrafficFeatures({ datasetId, fileId }) {
  const { language } = useLanguage()
  const { hash } = useLocation()
  const [params, setParams] = useSearchParams()
  const { source, loading, error } = useScientistEda(datasetId, fileId, true)
  const section = useRef(null)
  const text = (en, vi) => language === 'vi' ? vi : en
  const formatter = new Intl.NumberFormat(language === 'vi' ? 'vi-VN' : 'en-US', { maximumFractionDigits: 3 })
  const number = (value) => value == null ? text('Unknown', 'Chưa xác định') : formatter.format(value)

  useEffect(() => {
    if (hash === '#traffic-features' && source) section.current?.scrollIntoView({ block: 'start' })
  }, [hash, source])

  const changeMeasurement = (open) => setParams((current) => {
    const next = new URLSearchParams(current)
    next.set('feature', open ? 'measurement' : 'results')
    return next
  })

  return <div className="sci-eda" id="traffic-features" ref={section}>
    {loading && !source && <p role="status">{text('Loading traffic features…', 'Đang tải đặc trưng giao thông…')}</p>}
    {error != null && !source && <p role="alert">{text('Could not load the dataset for traffic features.', 'Không tải được dữ liệu xây dựng đặc trưng giao thông.')}</p>}
    {source && <ScientistFeaturePanel key={source.version} datasetId={datasetId} fileId={fileId}
      source={source} text={text} number={number} measurement={params.get('feature') === 'measurement'}
      onMeasurement={changeMeasurement} />}
  </div>
}
