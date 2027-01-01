import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Split } from 'lucide-react'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { useMayflyArtifact } from '../../../hooks/useMayflyArtifact'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import { readTemporalAggregation } from '../utils/mayflyTemporalAggregation'
import { readSplitPreview, readTrainTestArtifact } from '../utils/mayflyTrainTest'
import '../components/MayflyAssessment.css'
import './MayflyTemporalAggregationPage.css'

const RESOLUTIONS = { '30s': '30 giây', '5min': '5 phút', '15min': '15 phút' }
const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 6 })
const PAGE_SIZE = 15
const percent = new Intl.NumberFormat('vi-VN', { style: 'percent', maximumFractionDigits: 2 })
const durationShare = (days, config) => percent.format(days / (config.train_days + config.test_days))
const date = (value) => value.slice(0, 10).split('-').reverse().join('/')
const lastDate = (exclusive) => date(new Date(Date.parse(exclusive + 'Z') - 86_400_000).toISOString())

function useArtifact(filename) {
  const { data, error } = useMayflyArtifact('split', filename, readTrainTestArtifact)
  return { result: data, error }
}

function Table({ headers, rows }) {
  return <div className="mayfly-assessment__table">
    <table>
      <thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
      <tbody>{rows.map((row) => <tr key={row[0]}>
        <th scope="row">{row[0]}</th>
        {row.slice(1).map((value, index) => <td key={headers[index + 1]}>
          {typeof value === 'number' ? number.format(value) : value}
        </td>)}
      </tr>)}</tbody>
    </table>
  </div>
}

function SplitPreview({ config, result, split }) {
  const [page, setPage] = useState(0)
  const [view, setView] = useState(null)
  const files = result.files[split]
  const { result: index, error } = useArtifact(files.preview)
  useEffect(() => {
    if (!index) return
    const controller = new AbortController()
    readSplitPreview({
      index, offset: page * PAGE_SIZE, limit: PAGE_SIZE, config, result,
      fetchSeries: readTemporalAggregation, signal: controller.signal,
    }).then((rows) => {
      if (!controller.signal.aborted) setView({ page, rows })
    }).catch((reason) => {
      if (!controller.signal.aborted) setView({ page, error: reason.message })
    })
    return () => controller.abort()
  }, [index, page, config, result])
  const current = view?.page === page ? view : null
  const pageCount = Math.ceil(files.samples / PAGE_SIZE)

  if (error || current?.error) return <p role="alert">{error || current.error}</p>
  if (!files.samples) return <p>Không có mẫu trong tập này.</p>
  return <>
    {current?.rows ? <Table headers={['Forecast Origin', ...config.feature_columns, 'Target Volume (xe/5 phút)']}
      rows={current.rows} /> : <p role="status">Đang tải dữ liệu sau phân chia…</p>}
    <div className="mayfly-temporal__pagination">
      <span>{number.format(files.samples)} mẫu</span>
      {pageCount > 1 && <>
        <button type="button" className="sci-action-chip" disabled={page === 0} onClick={() => setPage(page - 1)}>Trước</button>
        <span>{number.format(page + 1)} / {number.format(pageCount)}</span>
        <button type="button" className="sci-action-chip" disabled={page + 1 >= pageCount} onClick={() => setPage(page + 1)}>Sau</button>
      </>}
    </div>
  </>
}

function SplitResults({ summary, detector }) {
  const { groupId } = useParams()
  const { config } = summary
  const results = summary.results.filter((row) => row.target_detector === detector)
  const [id, setId] = useState(results[0]?.configuration)
  const [split, setSplit] = useState('train')
  const result = results.find((row) => row.configuration === id)
  if (!result) return <p role="alert">Không có dữ liệu phân chia cho detector này.</p>
  return <>
    <section className="mayfly-assessment__card">
      <h2>Cấu hình phân chia dữ liệu</h2>
      <p>Detector mục tiêu: <strong>{detector}</strong> · {config.method} · Mốc chia {config.split_boundary.replace('T', ' ')} (giờ địa phương).</p>
      <Table headers={['Tập dữ liệu', 'Thời gian', 'Số ngày', 'Tỷ lệ thời gian']} rows={[
        ['Training Set', `${date(config.train.start)} – ${lastDate(config.train.end_exclusive)}`, config.train_days,
          durationShare(config.train_days, config)],
        ['Testing Set', `${date(config.test.start)} – ${lastDate(config.test.end_exclusive)}`, config.test_days,
          durationShare(config.test_days, config)],
      ]} />
    </section>
    <section className="mayfly-assessment__card">
      <h2>Kết quả phân chia</h2>
      <Table headers={['Configuration', 'Input Resolution', 'Input Steps', 'Features', 'Training Samples', 'Testing Samples']}
        rows={results.map((row) => [
          row.configuration, RESOLUTIONS[row.resolution], row.input_steps, row.input_features, row.training_samples, row.testing_samples,
        ])} />
      <p>Mốc Test chung của A1, A2 và A3: <strong>{number.format(config.common_test_samples[detector])}</strong>.</p>
    </section>
    <section className="mayfly-assessment__card">
      <h2>Dữ liệu sau phân chia</h2>
      <div className="mayfly-temporal__filters">
        <label>Configuration<select value={id} onChange={(event) => setId(event.target.value)}>
          {results.map((row) => <option key={row.configuration}>{row.configuration}</option>)}
        </select></label>
        <label>Tập dữ liệu<select value={split} onChange={(event) => setSplit(event.target.value)}>
          <option value="train">Training Set</option><option value="test">Testing Set</option>
        </select></label>
      </div>
      <SplitPreview key={`${id}/${split}`} config={config} result={result} split={split} />
    </section>
    <div className="mayfly-temporal__pagination">
      <Link className="sci-training-button" to={`/scientist/datasets/groups/${groupId}/mayfly-normalization?detector=${detector}`}>
        Tiền xử lý và chuẩn hóa dữ liệu
      </Link>
    </div>
  </>
}

export default function MayflyTrainTestPage() {
  const { groupId } = useParams()
  const [params] = useSearchParams()
  const { groups, isLoading, error } = useApprovedGroups()
  const allowed = groups.some((group) => group.group_id === groupId && isMayflyAssessmentGroup(group))
  const summary = useArtifact(allowed ? 'summary.json' : null)
  const detector = params.get('detector') || summary.result?.config.default_target_detector
  return <div className="sci-page sci-training-page mayfly-assessment mayfly-temporal">
    <ScientistBackLink to={`/scientist/datasets/groups/${groupId}/mayfly-target-construction${detector ? `?detector=${encodeURIComponent(detector)}` : ''}`}>
      Xây dựng Target
    </ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><Split size={26} aria-hidden="true" /></div>
      <div className="sci-training-hero__text"><h1>Chia dữ liệu huấn luyện và kiểm thử</h1><p>MnDOT Mayfly · I-94 Westbound</p></div>
    </header>
    {allowed && <MayflyWorkflowNav />}
    {error ? <p role="alert">{error}</p>
      : isLoading ? <p role="status">Đang kiểm tra quyền truy cập…</p>
        : !allowed ? <p role="alert">Batch này không có dữ liệu chia Train/Test Mayfly hoặc bạn chưa được cấp quyền.</p>
          : summary.error ? <p role="alert">{summary.error}</p>
            : summary.result ? <SplitResults key={detector} summary={summary.result} detector={detector} />
              : <p role="status">Đang tải kết quả…</p>}
  </div>
}
