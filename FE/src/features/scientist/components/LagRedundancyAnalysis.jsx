import { useState } from 'react'
import { useFeatureDateSplit } from '../../../hooks/useFeatureEda'
import { correlationColor, formatRankChange, informationColor } from '../utils/correlationColor'

const METRICS = [['pearson', 'Pearson'], ['spearman', 'Spearman'], ['mi', 'Mutual Information']]
const pairKey = ({ left, right }) => `${left}:${right}`
const pairLabel = ({ left, right }) => `Lag ${left} × Lag ${right}`

function RedundancyHeatmaps({ data, format, number, text }) {
  const maximum = data.pairs.reduce((max, pair) => Math.max(max, pair.mi ?? 0), 0)
  return <div className="lag-pearson__redundancy-heatmaps">
    {METRICS.map(([key, label]) => <section key={key}>
      <h3>{label} Redundancy Heatmap</h3>
      <div className={`lag-pearson__scale${key === 'mi' ? ' lag-pearson__scale--mi' : ''}`}>
        {key === 'mi' ? <><span>0</span><span>{format(maximum)} nat</span></> : <><span>−1</span><span>0</span><span>+1</span></>}
      </div>
      <div className="sci-training-table-scroll"><table className="sci-training-table lag-pearson__matrix">
        <thead><tr><th scope="col">Lag</th>{data.lags.map((lag) => <th key={lag} scope="col">Lag {lag}</th>)}</tr></thead>
        <tbody>{data.matrix.map((row, y) => <tr key={data.lags[y]}><th scope="row">Lag {data.lags[y]}</th>
          {row.map((cell, x) => {
            const value = x === y && key === 'mi' ? '—' : format(cell[key])
            return <td key={data.lags[x]} data-diagonal={x === y || undefined}
              title={`Lag ${data.lags[y]} × Lag ${data.lags[x]} · ${label}: ${value} · n = ${number(cell.n)}`}
              style={{ backgroundColor: key === 'mi' ? informationColor(cell.mi, maximum) : correlationColor(cell[key]) }}>
              <strong>{value}</strong><small>n = {number(cell.n)}</small>
            </td>
          })}
        </tr>)}</tbody>
      </table></div>
    </section>)}
  </div>
}

function RedundancyTables({ data, format, number, text }) {
  const [method, setMethod] = useState('mi')
  const [selectedK, setK] = useState(null)
  const k = selectedK ?? Math.min(3, data.lags.length)
  const pairs = [...data.pairs].sort((a, b) => (a.ranks[method] ?? Infinity) - (b.ranks[method] ?? Infinity))
  const baseline = new Map(data.pairs.map((pair) => [pairKey(pair), pair.ranks.mi]))
  const alternatives = data.sensitivity.map(({ pairs: values }) => new Map(values.map((pair) => [pairKey(pair), pair])))
  const headers = (labels) => <thead><tr>{labels.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
  const heading = (horizon) => `+${horizon} ${text('min', 'phút')}`
  return <>
    <h3>{text('Lag pair ranking', 'Xếp hạng cặp Lag')}</h3>
    <label>{text('Sort by', 'Sắp xếp theo')}{' '}
      <select value={method} onChange={(event) => setMethod(event.target.value)}>
        <option value="mi">MI</option><option value="pearson">|Pearson|</option><option value="spearman">|Spearman|</option>
      </select>
    </label>
    <div className="sci-training-table-scroll"><table className="sci-training-table">
      {headers([text('Rank', 'Hạng'), 'Lag A', 'Lag B', 'Pearson', '|Pearson|', 'Spearman', '|Spearman|', 'MI (nat)', 'n'])}
      <tbody>{pairs.map((pair) => <tr key={pairKey(pair)}>
        <td>{pair.ranks[method] ?? 'N/A'}</td><td>Lag {pair.left}</td><td>Lag {pair.right}</td>
        <td>{format(pair.pearson)}</td><td>{format(pair.pearson == null ? null : Math.abs(pair.pearson))}</td>
        <td>{format(pair.spearman)}</td><td>{format(pair.spearman == null ? null : Math.abs(pair.spearman))}</td>
        <td>{format(pair.mi)}</td><td>{number(pair.n)}</td>
      </tr>)}</tbody>
    </table></div>
    <h3>{text('Redundancy of Top-K lags by horizon', 'Độ dư thừa của nhóm Top-K theo Horizon')}</h3>
    <p>{text('Groups follow MI Relevance ranks. Averages exclude undefined pairs; these are not final feature sets.',
      'Nhóm lấy theo hạng MI Relevance. Trung bình bỏ qua các cặp N/A; đây không phải tập Lag cuối cùng.')}</p>
    <label>Top-K{' '}<select value={k} onChange={(event) => setK(Number(event.target.value))}>
      {data.lags.slice(1).map((_, index) => <option key={index + 2} value={index + 2}>{index + 2}</option>)}
    </select></label>
    <div className="sci-training-table-scroll"><table className="sci-training-table">
      {headers(['Horizon', 'Top-K Lag', text('Pairs', 'Số cặp'), 'MI TB (nat)', '|Pearson| TB', '|Spearman| TB'])}
      <tbody>{data.top_k.filter((group) => group.k === k).map((group) => <tr key={group.horizon}>
        <td>{heading(group.horizon)}</td>
        <td>{group.lags.length === k ? group.lags.map((lag) => `Lag ${lag}`).join(', ') : text('Insufficient ranked lags', 'Không đủ Lag có hạng')}</td>
        <td>{number(group.pair_count)}</td>
        {['mi', 'pearson', 'spearman'].map((metric) => <td key={metric}>{format(group.averages[metric])}
          {group.defined_pairs[metric] > 0 && <small> · {number(group.defined_pairs[metric])}/{number(group.pair_count)}</small>}
        </td>)}
      </tr>)}</tbody>
    </table></div>
    <h3>{text('MI redundancy sensitivity', 'Độ nhạy MI Redundancy')}</h3>
    <p>{text('Each cell shows MI (nat), rank, and rank change relative to the default.',
      'Mỗi ô hiển thị MI (nat), thứ hạng và mức đổi hạng so với cấu hình mặc định.')}</p>
    <div className="sci-training-table-scroll"><table className="sci-training-table">
      {headers([text('Lag pair', 'Cặp Lag'), ...data.sensitivity.map((item) => `k = ${item.n_neighbors}`)])}
      <tbody>{data.pairs.map((pair) => <tr key={pairKey(pair)}><th scope="row">{pairLabel(pair)}</th>
        {data.sensitivity.map(({ n_neighbors }, index) => {
          const estimate = alternatives[index].get(pairKey(pair))
          return <td key={n_neighbors}>{format(estimate?.mi)} / {estimate?.rank ?? 'N/A'}
            {n_neighbors !== data.configuration.n_neighbors && <small> · {formatRankChange(baseline.get(pairKey(pair)), estimate?.rank, text)}</small>}
          </td>
        })}
      </tr>)}</tbody>
    </table></div>
  </>
}

export default function LagRedundancyAnalysis({ api, jobId, text, number, format }) {
  const { data, loading, error, reload } = useFeatureDateSplit(api, jobId, 'dateSplitRedundancy')
  if (loading) return <p role="status">{text('Loading lag redundancy…', 'Đang tải phân tích độ dư thừa…')}</p>
  if (error) return <p role="alert">{text('Could not load lag redundancy.', 'Không tải được phân tích độ dư thừa.')}{' '}
    <button type="button" className="btn-secondary" onClick={reload}>{text('Retry', 'Thử lại')}</button></p>
  if (!data) return null
  const facts = [[text('Dataset', 'Tập dữ liệu'), data.dataset_name],
    [text('Train recording dates', 'Ngày ghi hình Train'), data.train_dates.map((date) => date.split('-').reverse().join('/')).join(' · ')],
    [text('Valid Train samples', 'Mẫu Train hợp lệ'), number(data.sample_count)],
    [text('Train recordings', 'Phiên ghi Train'), number(data.session_count)],
    [text('Lags / distinct pairs', 'Số Lag / số cặp khác nhau'), `${number(data.lags.length)} / ${number(data.pairs.length)}`],
    [text('MI estimator', 'Ước lượng MI'), data.estimator],
    ['n_neighbors / random_state', `${data.configuration.n_neighbors} / ${data.configuration.random_state}`],
    ['discrete_features', String(data.configuration.discrete_features)]]
  return <>
    <dl className="lag-pearson__facts">{facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {!data.sample_count || data.lags.length < 2 ? <p>{text('No eligible Train lag pairs.', 'Không có cặp Lag Train hợp lệ để phân tích.')}</p> : <>
      <p>{text('MI is the mean of both estimation directions (nat). The MI diagonal is not estimated. n counts valid Train pairs.',
        'MI là trung bình ước lượng hai chiều (nat). Không tính đường chéo MI. n là số cặp giá trị Train hợp lệ.')}</p>
      <RedundancyHeatmaps data={data} format={format} number={number} text={text} />
      <RedundancyTables key={data.split_id} data={data} format={format} number={number} text={text} />
      <p>{text('High redundancy does not make a lag unnecessary. Estimated zero MI does not prove independence.',
        'Độ dư thừa cao không có nghĩa Lag không cần thiết. MI ước lượng bằng 0 không chứng minh độc lập.')}</p>
    </>}
  </>
}
