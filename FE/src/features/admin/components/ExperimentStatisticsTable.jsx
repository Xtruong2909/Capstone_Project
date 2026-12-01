const MODEL_NAMES = {
  RANDOM_FOREST: 'Random Forest', PERSISTENCE: 'Persistence', HISTORICAL_AVERAGE: 'Historical Average',
}

export function ModelBadge({ model, compact = false }) {
  return <span title={MODEL_NAMES[model]} className={`exp-stat-model exp-stat-model--${model.toLowerCase()}`}>{compact && model === 'HISTORICAL_AVERAGE' ? 'Historical Avg.' : MODEL_NAMES[model] || model}</span>
}

export default function ExperimentStatisticsTable({ rows, scope, label, format, compact = false }) {
  const summary = scope === 'summary'
  const session = scope === 'session'
  const minimum = (row, key) => {
    const comparable = rows.filter((item) => item.horizon === row.horizon
      && (summary || (item.experiment_id === row.experiment_id && (!session || item.session_id === row.session_id))))
    return new Set(comparable.map((item) => item.model_type)).size < 2 ? null : Math.min(...comparable.map((item) => item[key]))
  }
  return <div className="exp-stat-table-wrap"><table className={`exp-stat-table${compact ? ' exp-stat-table--compact' : ''}`} aria-label={summary
    ? `${label('Trung bình MAE và RMSE theo batch', 'Mean MAE and RMSE across batches')}${compact ? ` +${rows[0]?.horizon}` : ''}`
    : label('Chi tiết MAE và RMSE', 'Detailed MAE and RMSE')}>
    <thead><tr>
      {!summary && <><th>Batch</th><th>{label('Thí nghiệm', 'Experiment')}</th></>}
      {session && <th>{label('Session ghi hình', 'Recording session')}</th>}
      {!compact && <th>{label('Mốc dự báo', 'Horizon')}</th>}<th>{label('Mô hình', 'Model')}</th>
      <th className="exp-stat-number">{summary && !compact ? label('MAE trung bình', 'Mean MAE') : 'MAE'}</th>
      <th className="exp-stat-number">{summary && !compact ? label('RMSE trung bình', 'Mean RMSE') : 'RMSE'}</th>
      {summary && !compact && <th className="exp-stat-number">Batch</th>}
      {!session && !compact && <th className="exp-stat-number">Session</th>}
      <th className="exp-stat-number">{label('Số mẫu', 'Samples')}</th>
    </tr></thead>
    <tbody>{rows.map((row) => <tr key={`${row.experiment_id || 'summary'}:${row.session_id || 'batch'}:${row.horizon}:${row.model_type}`}>
      {!summary && <><td className="exp-stat-nowrap"><strong>{row.group_name}</strong></td><td>{row.experiment_name}</td></>}
      {session && <td className="exp-stat-session">{row.session_name}</td>}
      {!compact && <td><span className={`exp-stat-horizon exp-stat-horizon--${row.horizon}`}>+{row.horizon} {label('phút', 'min')}</span></td>}
      <td><ModelBadge model={row.model_type} compact={compact} /></td>
      {['mae', 'rmse'].map((key) => <td key={key} className="exp-stat-number"><span className={row[key] === minimum(row, key) ? 'exp-stat-best' : ''}>{format(row[key])}</span></td>)}
      {summary && !compact && <td className="exp-stat-number">{row.batch_count}</td>}
      {!session && !compact && <td className="exp-stat-number">{row.session_count}</td>}
      <td className="exp-stat-number">{row.sample_count}</td>
    </tr>)}</tbody>
  </table></div>
}
