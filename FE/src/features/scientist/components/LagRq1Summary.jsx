import { useState } from 'react'
import { useRq1Summary } from '../../../hooks/useFeatureEda'
import { formatRankChange } from '../utils/correlationColor'

const LABELS = { pearson: 'Pearson', spearman: 'Spearman', mi: 'MI', redundancy: 'Lag Redundancy', date_split: 'Train / Validation / Test' }
const METHODS = ['pearson', 'spearman', 'mi']
const dateLabel = (date) => date.split('-').reverse().join('/')
const lagLabel = (lag) => lag == null ? 'N/A' : `Lag ${lag}`
const itemLabel = (item) => Array.isArray(item) ? item.map(lagLabel).join(' × ') : lagLabel(item)

function SummaryTable({ headers, rows }) {
  return <div className="sci-training-table-scroll"><table className="sci-training-table lag-pearson__summary-table">
    <thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>{row.map((value, column) => <td key={column}>{value ?? 'N/A'}</td>)}</tr>)}</tbody>
  </table></div>
}

function RankingAcrossHorizons({ data, text, format, horizon }) {
  const [method, setMethod] = useState('mi')
  const table = data.rankings[method]
  return <>
    <h3>{text('Rank changes across horizons', 'Thay đổi thứ hạng giữa các Horizon')}</h3>
    <label>{text('Method', 'Phương pháp')}{' '}
      <select value={method} onChange={(event) => setMethod(event.target.value)}>
        {METHODS.map((item) => <option key={item} value={item}>{LABELS[item]}</option>)}
      </select>
    </label>
    <SummaryTable headers={['Lag', ...data.horizons.map(horizon)]} rows={table.rows.map(({ lag, ranks }) => [lagLabel(lag),
      ...ranks.map((rank) => <span className="lag-pearson__rank-cell" style={{
        background: rank == null ? '#e5e7eb' : `rgba(21, 91, 188, ${0.12 + 0.52 * (data.lags.length - rank) / Math.max(data.lags.length - 1, 1)})`,
      }}>{rank ?? 'N/A'}</span>),
    ])} />
    <p>{text('Darker cells indicate ranks closer to 1.', 'Ô càng đậm thì thứ hạng càng gần 1.')}</p>
    <SummaryTable headers={[text('Horizon pair', 'Cặp Horizon'), text('Common lags', 'Lag chung'), 'Spearman ρ']}
      rows={table.similarity.map((row) => [`${horizon(row.first)} × ${horizon(row.second)}`, row.common, format(row.spearman)])} />
  </>
}

function SensitivitySummary({ title, data, base, format, text }) {
  return <details className="lag-pearson__rq1-sensitivity">
    <summary>{title}</summary>
    <SummaryTable headers={['n_neighbors', text('Leader', 'Đứng đầu'), text('Same leader as default', 'Cùng hạng 1 với mặc định'),
      text('Same ranks', 'Số hạng trùng'), 'Spearman ρ', 'Jaccard Top-K']}
      rows={data.configs.map((row) => [row.k, itemLabel(row.leader), row.same_leader == null ? 'N/A' : row.same_leader ? text('Yes', 'Có') : text('No', 'Không'),
        row.common ? `${row.same_rank}/${row.common}` : 'N/A', format(row.spearman), format(row.jaccard)])} />
    <SummaryTable headers={[text('Lag / pair', 'Lag / cặp Lag'), 'MI TB (nat)', 'SD (nat)', ...data.configs.map((row) => `k = ${row.k} · MI / ${text('rank', 'hạng')}`)]}
      rows={data.rows.map((row) => [itemLabel(row.item), format(row.mean), format(row.std),
        ...row.estimates.map((estimate) => `${format(estimate.value)} / ${estimate.rank ?? 'N/A'}${estimate.k !== base && estimate.change != null
          ? ` · ${formatRankChange(estimate.rank + estimate.change, estimate.rank, text)}` : ''}`),
      ])} />
  </details>
}

export default function LagRq1Summary({ api, jobId, text, number, format }) {
  const [k, setK] = useState(undefined)
  const state = useRq1Summary(api, jobId, k)
  const { data, loading, error, detail, busy, actionError } = state
  const horizon = (h) => `+${h} ${text('min', 'phút')}`
  const yesNo = (value) => value == null ? 'N/A' : value ? text('Yes', 'Có') : text('No', 'Không')
  const pairLabel = (pair) => `${lagLabel(pair.left)} × ${lagLabel(pair.right)}`
  const pct = (value) => value == null ? 'N/A' : `${number(value * 100)}%`
  return <section className="lag-pearson__rq1">
    <h3>{text('RQ1 Summary', 'Tổng hợp kết quả RQ1')}</h3>
    {loading && <p role="status">{text('Loading summary…', 'Đang tải tổng hợp…')}</p>}
    {error && <div className="sci-training-alert" role="alert">
      {detail?.code === 'incomplete_analysis' ? <>
        <p>{text('Saved results are missing:', 'Chưa có kết quả đã lưu:')} {detail.missing.map((name) => LABELS[name] ?? name).join(', ')}.</p>
        <button type="button" className="btn-secondary" disabled={busy} onClick={state.prepare}>
          {busy ? text('Preparing…', 'Đang bổ sung…') : text('Run missing analyses', 'Chạy các phân tích còn thiếu')}
        </button>
      </> : <p>{detail?.code === 'incompatible_analysis'
        ? text('Saved analyses use incompatible data or settings. No summary was generated.', 'Kết quả đã lưu không đồng nhất về dữ liệu hoặc cấu hình. Hệ thống không tạo tổng hợp.')
        : text('Could not load the RQ1 summary.', 'Không tải được tổng hợp RQ1.')}</p>}
      {' '}<button type="button" className="btn-secondary" onClick={state.reload} disabled={busy}>{text('Retry', 'Thử lại')}</button>
    </div>}
    {actionError && <p role="alert">{text('The action failed. Try again.', 'Không hoàn thành thao tác. Vui lòng thử lại.')}</p>}
    {data && <>
      <div className="lag-pearson__summary-actions">
        <label>Top-K{' '}<select value={data.k} onChange={(event) => setK(Number(event.target.value))}>
          {data.lags.map((_, index) => <option key={index + 1} value={index + 1}>{index + 1}</option>)}
        </select></label>
        {['csv', 'json'].map((file) => <button type="button" key={file} className="btn-secondary" disabled={busy}
          onClick={() => state.download(file)}>{text('Export', 'Xuất')} {file.toUpperCase()}</button>)}
      </div>
      <dl className="lag-pearson__facts">{[
        [text('Dataset', 'Tập dữ liệu'), data.dataset_name],
        [text('Split', 'Cấu hình chia'), Object.entries(data.split_dates).map(([date, group]) => `${dateLabel(date)} · ${group}`).join(' | ')],
        [text('Train dates', 'Ngày ghi hình Train'), data.train_dates.map(dateLabel).join(' · ')],
        [text('Valid Train samples', 'Mẫu Train hợp lệ'), number(data.sample_count)],
        [text('Train recordings / with samples', 'Phiên Train / phiên có mẫu'), `${number(data.session_count)} / ${number(data.sessions_with_samples)}`],
        [text('Candidate lags', 'Lag ứng viên'), number(data.lags.length)],
        ['Horizon', data.horizons.map(horizon).join(' · ')],
        [text('MI configuration', 'Cấu hình MI'), `${data.estimator} · k=${data.configuration.n_neighbors} · discrete_features=${data.configuration.discrete_features} · seed=${data.configuration.random_state}`],
      ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      {!data.sample_count && <p role="status">{text('No valid Train samples. Comparisons are undefined.', 'Không có mẫu Train hợp lệ. Các so sánh không xác định.')}</p>}
      <h3>{text('Leading lags by horizon', 'Lag đứng đầu theo Horizon')}</h3>
      <div className="lag-pearson__facts">{data.leaders.map(({ horizon: h, leaders }) => <div key={h}>
        <strong>{horizon(h)}</strong><p>{METHODS.map((method) => `${LABELS[method]}: ${lagLabel(leaders[method]?.lag)}`).join(' · ')}</p>
      </div>)}</div>
      <SummaryTable headers={['Horizon', 'Lag |Pearson|', 'Pearson r', 'Lag |Spearman|', 'Spearman ρ', 'Lag MI', 'MI (nat)', text('Agreement', 'Đồng thuận')]}
        rows={data.leaders.map(({ horizon: h, leaders, agreement }) => [horizon(h), ...METHODS.flatMap((method) => [lagLabel(leaders[method]?.lag), format(leaders[method]?.[method])]),
          agreement == null ? 'N/A' : `${agreement}/3`])} />
      <RankingAcrossHorizons data={data} text={text} format={format} horizon={horizon} />
      <h3>{text('Method agreement', 'Đồng thuận giữa các phương pháp')}</h3>
      <p>{text('Exact score ties follow the saved order (lower Lag first). Undefined ranks are excluded; rank correlation and match rates use common lags only. Top-K overlap requires K ranked items on both sides.',
        'Khi điểm bằng nhau, giữ thứ tự đã lưu (Lag nhỏ đứng trước). Bỏ hạng N/A; tương quan và tỷ lệ trùng hạng chỉ tính trên Lag chung. Jaccard cần đủ K mục có hạng ở cả hai phía.')}</p>
      <SummaryTable headers={['Horizon', text('Methods', 'Phương pháp'), text('Same leader', 'Cùng hạng 1'), text('Same / common ranks', 'Hạng trùng / Lag chung'), text('Match rate', 'Tỷ lệ trùng'), 'Spearman ρ', 'Jaccard Top-K']}
        rows={data.agreement.map((row) => [horizon(row.horizon), `${LABELS[row.first]} × ${LABELS[row.second]}`, yesNo(row.same_leader),
          `${row.same_rank}/${row.common}`, pct(row.match_rate), format(row.spearman), format(row.jaccard)])} />
      <h3>{text('Lag redundancy', 'Độ dư thừa giữa các Lag')}</h3>
      <p>{text('Mean MI across distinct pairs:', 'MI Redundancy trung bình của các cặp khác nhau:')} {format(data.redundancy.mean_mi)} nat
        {' · '}{number(data.redundancy.defined_pairs)}/{number(data.redundancy.total_pairs)} {text('defined pairs', 'cặp xác định')}.</p>
      <SummaryTable headers={[text('Metric', 'Chỉ số'), text('Leading pairs', 'Cặp đứng đầu')]}
        rows={METHODS.map((method) => [method === 'mi' ? 'MI (nat)' : `|${LABELS[method]}|`,
          data.redundancy.strongest[method].map((pair) => `${pairLabel(pair)} (${format(method === 'mi' ? pair.mi : Math.abs(pair[method]))})`).join(' · ') || 'N/A'])} />
      <h3>{text('Relevance and redundancy of Top-K', 'Relevance và Redundancy của Top-K')}</h3>
      <p>{text('The redundancy matrix is computed once on Train. Differences reflect different lag groups, not a change in the matrix.',
        'Ma trận dư thừa tính một lần trên Train. Chênh lệch theo Horizon đến từ nhóm Lag khác nhau, không phải do ma trận thay đổi.')}</p>
      <SummaryTable headers={['Horizon', 'Top-K Lag', 'MI Relevance TB (nat)', 'MI Redundancy TB (nat)', text('Valid MI pairs', 'Cặp MI hợp lệ'), '|Pearson| TB', '|Spearman| TB']}
        rows={data.top_k.map((row) => [horizon(row.horizon), row.lags.length === data.k ? row.lags.map(lagLabel).join(', ') : text('Insufficient ranked lags', 'Không đủ Lag có hạng'),
          format(row.mi_relevance), format(row.averages.mi), `${row.defined_pairs.mi}/${row.pair_count}`, format(row.averages.pearson), format(row.averages.spearman)])} />
      <h3>{text('MI sensitivity', 'Độ ổn định của MI')}</h3>
      <p>{text('Sensitivity to estimator settings, not confidence intervals. SD requires at least two defined estimates. The default is unchanged.',
        'Đây là độ nhạy theo tham số ước lượng, không phải khoảng tin cậy. SD cần ít nhất hai ước lượng hợp lệ. Không đổi cấu hình mặc định.')}</p>
      {data.sensitivity.relevance.map((item) => <SensitivitySummary key={item.horizon} title={`MI Relevance · ${horizon(item.horizon)}`} data={item}
        base={data.configuration.n_neighbors} format={format} text={text} />)}
      <SensitivitySummary title="MI Redundancy" data={data.sensitivity.redundancy} base={data.configuration.n_neighbors} format={format} text={text} />
      <h3>{text('Research findings', 'Phát hiện nghiên cứu')}</h3>
      <ul>{data.findings.map((finding) => <li key={finding}>{finding}</li>)}</ul>
      <h3>{text('Preliminary RQ1 conclusion', 'Kết luận sơ bộ RQ1')}</h3>
      <ul>
        <li><strong>Lag Relevance:</strong> {data.findings[0]} {data.findings[2]}</li>
        <li><strong>Lag Redundancy:</strong> {data.findings[3]} {data.findings[4]}</li>
        <li><strong>Research Implication:</strong> {text('The observed rankings and overlap can guide experiments with horizon-specific MI and mRMR, not select a final lag set.',
          'Thứ hạng và độ trùng quan sát được là cơ sở đặt giả thuyết để thử nghiệm MI riêng theo Horizon và mRMR, không phải để chốt tập Lag.')}</li>
      </ul>
      <p>{text(`Limitations: ${number(data.sample_count)} Train samples, temporal dependence, MI estimator sensitivity, and a single analyzed scope. Out-of-sample forecast accuracy has not been verified.`,
        `Hạn chế: ${number(data.sample_count)} mẫu Train, các mẫu phụ thuộc theo thời gian, MI nhạy với tham số và kết quả chỉ thuộc phạm vi batch đang phân tích. Chưa kiểm chứng hiệu quả dự báo ngoài mẫu.`)}</p>
    </>}
  </section>
}
