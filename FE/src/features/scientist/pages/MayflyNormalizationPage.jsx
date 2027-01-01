import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { SlidersHorizontal } from 'lucide-react'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useApprovedGroups } from '../../../hooks/useScientistData'
import { useMayflyNormalization, useNormalizedColumn } from '../../../hooks/useMayflyNormalization'
import ScientistBackLink from '../components/ScientistBackLink'
import MayflyWorkflowNav from '../components/MayflyWorkflowNav'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import '../components/MayflyAssessment.css'
import './MayflyTemporalAggregationPage.css'
import './MayflyNormalizationPage.css'

const format = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 8 }).format
const resolutions = { '30s': '30 giây', '5min': '5 phút', '15min': '15 phút' }
const size = shape => shape.map(format).join(' × ')

function Table({ headers, rows }) {
  return <div className="mayfly-assessment__table">
    <table><thead><tr>{headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row[0]}>{row.map((value, i) =>
        <td key={headers[i]}>{typeof value === 'number' ? format(value) : value}</td>)}</tr>)}</tbody>
    </table>
  </div>
}

function Distribution({ title, bins, color }) {
  const data = bins.counts.map((count, i) => ({
    range: format(bins.edges[i]) + ' – ' + format(bins.edges[i + 1]),
    count,
  }))
  return <div>
    <strong>{title}</strong>
    <ResponsiveContainer width="100%" height={215}>
      <BarChart data={data} margin={{ top: 14, right: 15 }}>
        <XAxis dataKey="range" tickFormatter={range => range.split(' – ')[0]} interval={5} fontSize={11} />
        <YAxis allowDecimals={false} tickFormatter={format} fontSize={11} />
        <Tooltip formatter={value => [format(value), 'Số mẫu']} />
        <Bar dataKey="count" fill={color} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  </div>
}

function Details({ api, result }) {
  const [config, setConfig] = useState('A1')
  const [side, setSide] = useState('train')
  const [index, setIndex] = useState(0)
  const [offset, setOffset] = useState(0)
  const selected = result.results.find(r => r.configuration === config)
  const { data, error } = useNormalizedColumn(api, result.run_id, config, side, index, offset)
  const update = setter => event => { setter(event.target.value); setOffset(0) }
  const count = selected.partitions[side].after[0]
  return <section className="mayfly-assessment__card">
    <h2>Thông số theo đặc trưng</h2>
    <div className="mayfly-temporal__filters">
      <label>Cấu hình<select value={config} onChange={update(setConfig)}>
        {result.results.map(r => <option key={r.configuration} value={r.configuration}>{r.configuration} · {resolutions[r.resolution]}</option>)}
      </select></label>
    </div>
    <Table headers={['Đặc trưng', 'Ngưỡng trên', 'Ô chặn Train', 'Ô chặn Test', 'Min Train sau chặn', 'Max Train sau chặn']}
      rows={selected.features.map(f => [f.name, f.threshold ?? 'Không áp dụng', f.train, f.test, f.minimum, f.maximum])} />
    <h2>Dữ liệu trước và sau chuẩn hóa</h2>
    <div className="mayfly-temporal__filters">
      <label>Tập dữ liệu<select value={side} onChange={update(setSide)}>
        <option value="train">Train</option><option value="test">Test</option>
      </select></label>
      <label>Đặc trưng<select value={index} onChange={update(v => setIndex(Number(v)))}>
        {selected.features.map((f, i) => <option key={f.name} value={i}>{f.name}</option>)}
      </select></label>
    </div>
    {error ? <p role="alert">{error}</p> : !data ? <p role="status">Đang đọc dữ liệu…</p> : <>
      <div className="mayfly-assessment__summary">
        <Distribution title="Phân phối đầu vào · Số mẫu" bins={data.before} color="#2563eb" />
        <Distribution title="Sau chuẩn hóa · Số mẫu" bins={data.after} color="#059669" />
      </div>
      <Table headers={['Forecast Origin', 'Đầu vào', 'Sau Winsorization', 'Sau Min–Max']}
        rows={data.rows.map(([t, x, z]) => [t.replace('T',' '), x, Math.min(x, selected.features[index].threshold ?? Infinity), z])} />
      <div className="mayfly-temporal__pagination">
        <button className="sci-action-chip" disabled={!offset} onClick={() => setOffset(offset - 15)}>Trước</button>
        {format(offset + 1)} – {format(offset + data.rows.length)} / {format(count)}
        <button className="sci-action-chip" disabled={offset + 15 >= count} onClick={() => setOffset(offset + 15)}>Sau</button>
      </div>
    </>}
  </section>
}

function Workflow({ groupId, detector, savedId, onSave }) {
  const { api, options, change, execute, error, busy, ran, result, saved } =
    useMayflyNormalization(groupId, detector, savedId, onSave)
  return <>
    <section className="mayfly-assessment__card">
      <h2>Đầu vào</h2>
      <p>A1 · 30 giây, A2 · 5 phút, A3 · 15 phút. Mỗi mẫu có 200 đặc trưng Volume và Occupancy từ 5 detector. Giữ nguyên Target Volume 5 phút của detector {detector}.</p>
      <p>Train: 01–20/04/2016 · Test: 21–30/04/2016.</p>
    </section>
    <section className="mayfly-assessment__card">
      <h2>Cấu hình</h2>
      <form onSubmit={e => { e.preventDefault(); execute() }}>
        <fieldset className="mayfly-temporal__filters" disabled={Boolean(busy)}>
          <label>Winsorization<select value={options.scope} onChange={e => change({scope:e.target.value})}>
            <option value="volume">Volume</option><option value="both">Volume và Occupancy</option>
            <option value="none">Không chặn thêm</option>
          </select></label>
          <label>Phân vị trên (%)<input type="number" required min="0.000001" max="100" step="any"
            disabled={options.scope === 'none'} value={options.percentile}
            onChange={e => change({percentile:e.target.value})} /></label>
          <label>Min–Max Scaling<select value={options.scale} onChange={e => change({scale:e.target.value})}>
            <option value="0:1">[0, 1]</option><option value="-1:1">[-1, 1]</option>
          </select></label>
          <button type="button" className="sci-action-chip" onClick={() => change()}>Khôi phục mặc định</button>
          <button className="sci-training-button" type="submit">{ran ? 'Chạy lại' : 'Chạy'}</button>
        </fieldset>
      </form>
      {busy && <p role="status">{busy}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
    {result && <>
      <section className="mayfly-assessment__card">
        <h2>Kết quả chuẩn hóa</h2>
        <Table headers={['Cấu hình','Train trước','Train sau','Test trước','Test sau','Ô chặn Train','Ô chặn Test','Ô Test ngoài miền']}
          rows={result.results.map(({configuration, resolution, partitions:{train, test}}) =>
            [configuration + ' · ' + resolutions[resolution], size(train.before), size(train.after), size(test.before), size(test.after), train.clipped, test.clipped, test.outside])} />
        <p>Kích thước: số mẫu × số đặc trưng. Số ô bị chặn chỉ tính trong lần xử lý này.</p>
        <p><strong>Kiểm tra rò rỉ dữ liệu:</strong> Đã kiểm tra Target Train kết thúc không muộn hơn 00:00 ngày 21/04, Test bắt đầu từ mốc này. Chỉ fit trên Train ({result.results.map(r => r.configuration + ': ' + format(r.fit_samples)).join(' · ')} mẫu). Target giữ nguyên.</p>
      </section>
      <Details key={result.run_id} api={api} result={result} />
      <section className="mayfly-assessment__card">
        <h2>Đầu ra</h2>
        <p>Ba bộ Train/Test đã chuẩn hóa, Target gốc và thông số biến đổi từng đặc trưng.</p>
        <div className="mayfly-temporal__pagination">
          <button className="sci-action-chip" disabled={saved || Boolean(busy)} onClick={() => execute(true)}>{saved ? 'Đã lưu kết quả' : 'Lưu kết quả'}</button>
          {saved && !busy
            ? <Link className="sci-training-button" to={`/scientist/datasets/groups/${groupId}/mayfly-forest?detector=${detector}&run=${result.run_id}`}>Tiếp tục</Link>
            : <button className="sci-training-button" disabled>Tiếp tục</button>}
        </div>
      </section>
    </>}
  </>
}

export default function MayflyNormalizationPage() {
  const { groupId } = useParams()
  const [params, setParams] = useSearchParams()
  const detector = params.get('detector') || '940'
  const { groups, isLoading, error } = useApprovedGroups()
  const allowed = groups.some(g => g.group_id === groupId && isMayflyAssessmentGroup(g))
  return <div className="sci-page sci-training-page mayfly-assessment mayfly-temporal mayfly-normalization">
    <ScientistBackLink to={`/scientist/datasets/groups/${groupId}/mayfly-train-test?detector=${encodeURIComponent(detector)}`}>Chia dữ liệu huấn luyện và kiểm thử</ScientistBackLink>
    <header className="sci-training-hero">
      <div className="sci-training-hero__icon"><SlidersHorizontal size={26} /></div>
      <div className="sci-training-hero__text"><h1>Tiền xử lý và chuẩn hóa dữ liệu</h1>
        <p>MnDOT Mayfly · Hạn chế ảnh hưởng của giá trị cực đoan và đưa các đặc trưng về cùng thang đo.</p></div>
    </header>
    {allowed && <MayflyWorkflowNav />}
    {isLoading ? <p role="status">Đang kiểm tra quyền…</p> : error || !allowed ? <p role="alert">{error || 'Không có quyền truy cập Mayfly.'}</p>
      : <Workflow key={groupId + detector} groupId={groupId} detector={detector} savedId={params.get('run')}
        onSave={run => setParams(run ? {detector, run} : {detector}, {replace:true})} />}
  </div>
}
