import { useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useFeatureDateSplit } from '../../../hooks/useFeatureEda'
import { correlationColor, formatRankChange, informationColor } from '../utils/correlationColor'
import LagRedundancyAnalysis from './LagRedundancyAnalysis'
import LagRq1Summary from './LagRq1Summary'
import './LagPearsonAnalysis.css'

const COLORS = ['#2456af', '#147a62', '#b44835']
const METHODS = [['pearson', 'Pearson Correlation'], ['spearman', 'Spearman Correlation'],
  ['mi', 'Mutual Information'], ['redundancy', 'Lag Redundancy Analysis'], ['rq1', 'RQ1 Summary']]

function MISensitivity({ data, horizonLabel, format, text }) {
  return <>
    <h3>{text('MI sensitivity to n_neighbors', 'Độ nhạy MI theo n_neighbors')}</h3>
    <p>{text('Rank changes are relative to the default configuration.', 'Đổi hạng được tính so với cấu hình mặc định.')}</p>
    <div className="sci-training-table-scroll"><table className="sci-training-table">
      <thead><tr><th scope="col">Horizon</th><th scope="col">Lag</th>
        {data.sensitivity.map(({ n_neighbors }) => <th scope="col" key={n_neighbors}>k = {n_neighbors} · MI / {text('rank', 'hạng')}</th>)}
      </tr></thead>
      <tbody>{data.horizons.flatMap((horizon, column) => data.lags.map((lag, row) => {
        const baseline = data.rankings[column].lags.find((item) => item.lag === lag)?.rank
        return <tr key={`${horizon}:${lag}`}><td>{horizonLabel(horizon)}</td><td>Lag {lag}</td>
          {data.sensitivity.map(({ n_neighbors, matrix, rankings }) => {
            const rank = rankings[column].lags.find((item) => item.lag === lag)?.rank
            const change = rank != null && baseline != null ? baseline - rank : null
            return <td key={n_neighbors}>{format(matrix[row][column].mi)} / {rank ?? 'N/A'}
              {n_neighbors !== data.configuration.n_neighbors && change != null &&
                <small> · {change > 0 ? `${text('Up', 'Tăng')} ${change}` : change < 0 ? `${text('Down', 'Giảm')} ${-change}` : text('Unchanged', 'Không đổi')}</small>}
            </td>
          })}
        </tr>
      }))}</tbody>
    </table></div>
  </>
}

function RankComparison({ pearson, spearman, mi, horizonLabel, format, text }) {
  const headers = ['Horizon', 'Lag', 'Pearson', text('Pearson rank', 'Hạng Pearson'),
    'Spearman', text('Spearman rank', 'Hạng Spearman'), 'MI (nat)', text('MI rank', 'Hạng MI'),
    text('Pearson → Spearman rank change', 'Đổi hạng Pearson → Spearman'),
    text('Pearson → MI rank change', 'Đổi hạng Pearson → MI')]
  return <div className="sci-training-table-scroll"><table className="sci-training-table">
    <thead><tr>{headers.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
    <tbody>{spearman.horizons.flatMap((horizon, column) => {
      const pColumn = pearson.horizons.indexOf(horizon)
      const pRanks = new Map(pearson.rankings.find((item) => item.horizon === horizon)?.lags.map((item) => [item.lag, item.rank]))
      const sRanks = new Map(spearman.rankings.find((item) => item.horizon === horizon)?.lags.map((item) => [item.lag, item.rank]))
      const mColumn = mi?.horizons.indexOf(horizon)
      const mRanks = new Map(mi?.rankings.find((item) => item.horizon === horizon)?.lags.map((item) => [item.lag, item.rank]))
      return spearman.lags.map((lag, row) => {
        const before = pRanks.get(lag)
        const after = sRanks.get(lag)
        const miRank = mRanks.get(lag)
        const p = pearson.matrix[pearson.lags.indexOf(lag)]?.[pColumn]?.pearson
        return <tr key={`${horizon}:${lag}`}>
          <td>{horizonLabel(horizon)}</td><td>Lag {lag}</td><td>{format(p)}</td><td>{before ?? 'N/A'}</td>
          <td>{format(spearman.matrix[row][column].spearman)}</td><td>{after ?? 'N/A'}</td>
          <td>{format(mi?.matrix[mi.lags.indexOf(lag)]?.[mColumn]?.mi)}</td><td>{miRank ?? 'N/A'}</td>
          <td>{formatRankChange(before, after, text)}</td><td>{formatRankChange(before, miRank, text)}</td>
        </tr>
      })
    })}</tbody>
  </table></div>
}

export default function LagPearsonAnalysis({ api, jobId, text, number }) {
  const [method, setMethod] = useState('pearson')
  const [comparisonOpen, openComparison] = useState(false)
  const pearson = useFeatureDateSplit(api, jobId, 'dateSplitPearson')
  const spearman = useFeatureDateSplit(api, comparisonOpen ? jobId : null, 'dateSplitSpearman')
  const mutualInformation = useFeatureDateSplit(api, comparisonOpen ? jobId : null, 'dateSplitMI')
  const { data, loading, error, reload } = { pearson, spearman, mi: mutualInformation }[method] ?? {}
  const isMI = method === 'mi'
  const label = { pearson: 'Pearson', spearman: 'Spearman', mi: 'Mutual Information' }[method]
  const maxMI = isMI && data ? Math.max(0, ...data.matrix.flatMap((row) => row.map((cell) => cell.mi ?? 0))) : 0
  const cellColor = (value) => isMI ? informationColor(value, maxMI) : correlationColor(value)
  const formatter = new Intl.NumberFormat(text('en-US', 'vi-VN'), { minimumFractionDigits: 3, maximumFractionDigits: 3 })
  const format = (value) => value == null ? 'N/A' : formatter.format(value)
  const horizonLabel = (horizon) => `+${horizon} ${text('min', 'phút')}`
  const chartRows = data?.lags.map((lag, index) => ({
    lag: `Lag ${lag}`,
    ...Object.fromEntries(data.horizons.map((horizon, column) => [`h${horizon}`, data.matrix[index][column][method]])),
  }))
  return <section className="validation-panel lag-pearson">
    <h2>{text('Lag Feature Analysis', 'Phân tích đặc trưng độ trễ')}</h2>
    <div className="lag-pearson__tabs" role="group" aria-label={text('Analysis method', 'Phương pháp phân tích')}>
      {METHODS.map(([key, name]) => <button key={key} type="button" aria-pressed={key === method} onClick={() => {
        setMethod(key)
        if (key === 'spearman' || key === 'mi') openComparison(true)
      }}>{name}</button>)}
    </div>
    {method === 'redundancy' && <LagRedundancyAnalysis api={api} jobId={jobId} text={text} number={number} format={format} />}
    {method === 'rq1' && <LagRq1Summary key={jobId} api={api} jobId={jobId} text={text} number={number} format={format} />}
    {loading && <p role="status">{text(`Loading ${label} analysis…`, `Đang tải kết quả ${label}…`)}</p>}
    {error && <p role="alert">{text(`Could not load ${label} analysis.`, `Không tải được kết quả ${label}.`)}{' '}
      <button type="button" className="btn-secondary" onClick={reload}>{text('Retry', 'Thử lại')}</button></p>}
    {data && <>
      <dl className="lag-pearson__facts">
        {[
          [text('Dataset', 'Tập dữ liệu'), data.dataset_name],
          [text('Train recording dates', 'Ngày ghi hình Train'), data.train_dates.map((date) => date.split('-').reverse().join('/')).join(' · ')],
          [text('Valid Train samples', 'Mẫu Train hợp lệ'), number(data.sample_count)],
          [text('Train recordings', 'Phiên ghi Train'), number(data.session_count)],
          [text('Lag count', 'Số Lag'), number(data.lags.length)],
          ['Horizon', data.horizons.map(horizonLabel).join(' · ')],
          ...(isMI ? [[text('Estimator', 'Phương pháp ước lượng'), data.estimator], ['n_neighbors', number(data.configuration.n_neighbors)]] : []),
        ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      {!data.sample_count && <p role="status">{text('No valid Train samples for this split.', 'Lần chia này không có mẫu Train hợp lệ để phân tích.')}</p>}
      {data.sample_count > 0 && <>
        <h3>{isMI ? `${label} Heatmap (nat)` : `${label} Correlation Heatmap`}</h3>
        <div className={`lag-pearson__scale${isMI ? ' lag-pearson__scale--mi' : ''}`}>
          {isMI ? <><span>0</span><span>{format(maxMI)} nat</span></> : <><span>−1</span><span>0</span><span>+1</span></>}
        </div>
        <div className="sci-training-table-scroll"><table className="sci-training-table lag-pearson__matrix">
          <thead><tr><th scope="col">Lag</th>{data.horizons.map((horizon) => <th scope="col" key={horizon}>{horizonLabel(horizon)}</th>)}</tr></thead>
          <tbody>{data.lags.map((lag, row) => <tr key={lag}><th scope="row">Lag {lag}</th>
            {data.matrix[row].map((cell, column) => <td key={data.horizons[column]} style={{ backgroundColor: cellColor(cell[method]) }}>
              <strong>{format(cell[method])}</strong><small>n = {number(cell.n)}</small>
            </td>)}
          </tr>)}</tbody>
        </table></div>
        <p>{isMI ? text('Flow counts are treated as continuous. N/A means too few valid pairs; n is the valid Train pair count.',
          'Lưu lượng đếm được xem là biến liên tục. N/A: không đủ cặp hợp lệ; n là số cặp Train hợp lệ.')
          : text('N/A indicates fewer than two valid pairs or zero variance. n is the number of valid Train pairs.',
            'N/A: không đủ hai cặp hợp lệ hoặc biến không có phương sai. n là số cặp Train hợp lệ.')}</p>
        <h3>{text(`${label} by lag and horizon`, `So sánh ${label} theo Lag và Horizon`)}</h3>
        {data.rankings.some((ranking) => ranking.lags.length) ? <div className="lag-pearson__chart">
          <ResponsiveContainer width="100%" height="100%"><LineChart data={chartRows}>
            <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="lag" />
            <YAxis domain={isMI ? [0, 'auto'] : [-1, 1]} ticks={isMI ? undefined : [-1, -0.5, 0, 0.5, 1]} unit={isMI ? ' nat' : undefined} />
            <Tooltip formatter={(value) => isMI ? `${format(value)} nat` : format(value)} /><Legend />
            {data.horizons.map((horizon, index) => <Line key={horizon} dataKey={`h${horizon}`} name={horizonLabel(horizon)}
              stroke={COLORS[index % COLORS.length]} strokeWidth={2} connectNulls={false} isAnimationActive={false} />)}
          </LineChart></ResponsiveContainer>
        </div> : <p>{text('No defined coefficients to plot.', 'Không có hệ số xác định để vẽ.')}</p>}
        <h3>{isMI ? text('Ranking by MI', 'Xếp hạng theo MI') : text(`Ranking by absolute ${label}`, `Xếp hạng theo |${label}|`)}</h3>
        <div className="lag-pearson__rankings">{data.rankings.map(({ horizon, lags }) => <div key={horizon} className="sci-training-table-scroll">
          <table className="sci-training-table"><caption>{horizonLabel(horizon)}</caption>
            <thead><tr>{[text('Rank', 'Hạng'), 'Lag', isMI ? 'MI (nat)' : label, isMI ? text('Valid pairs', 'Cặp hợp lệ') : `|${label}|`].map((heading) => <th key={heading} scope="col">{heading}</th>)}</tr></thead>
            <tbody>{lags.length ? lags.map((row) => <tr key={row.lag}>
              <td>{number(row.rank)}</td><td>Lag {row.lag}</td><td>{format(row[method])}</td><td>{isMI ? number(row.n) : format(row.absolute)}</td>
            </tr>) : <tr><td colSpan={4}>N/A</td></tr>}</tbody>
          </table>
        </div>)}</div>
        {isMI && <MISensitivity data={data} horizonLabel={horizonLabel} format={format} text={text} />}
        {method !== 'pearson' && <>
          <h3>{text('Compare Pearson, Spearman and MI', 'Đối chiếu Pearson, Spearman và MI')}</h3>
          <p>{text('Compare ranks, not raw magnitudes: MI and correlations use different scales.', 'Đối chiếu thứ hạng, không so trực tiếp độ lớn MI với các hệ số tương quan.')}</p>
          {[['Pearson', pearson], ['Spearman', spearman], ['MI', mutualInformation]].map(([name, state]) => state.loading
            ? <p key={name} role="status">{text(`Loading ${name} for comparison…`, `Đang tải ${name} để đối chiếu…`)}</p>
            : state.error && <p key={name} role="alert">{text(`Could not load ${name}.`, `Không tải được ${name}.`)}{' '}
              <button type="button" className="btn-secondary" onClick={state.reload}>{text('Retry', 'Thử lại')}</button></p>)}
          {pearson.data?.split_id === data.split_id && spearman.data?.split_id === data.split_id &&
            <RankComparison pearson={pearson.data} spearman={spearman.data}
              mi={mutualInformation.data?.split_id === data.split_id ? mutualInformation.data : null}
              horizonLabel={horizonLabel} format={format} text={text} />}
        </>}
      </>}
      <p>{isMI ? text('An estimate of zero does not prove independence. High MI does not guarantee better forecasts or automatically select lags.',
        'MI ước lượng bằng 0 không chứng minh độc lập. MI cao không bảo đảm dự báo tốt hơn và không được dùng để tự động chọn Lag.')
        : text('A higher correlation does not guarantee better forecasts. No lag is automatically removed.',
          'Tương quan cao hơn không bảo đảm dự báo chính xác hơn. Phân tích này không tự động loại Lag nào.')}</p>
    </>}
  </section>
}
