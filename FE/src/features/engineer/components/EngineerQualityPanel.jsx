import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, RefreshCw, ShieldAlert, ShieldCheck } from 'lucide-react'
import { useEngineerQuality } from '../../../hooks/useEngineerQuality'
import { useLanguage } from '../../../hooks/useLanguage'

function statusBadge(status) {
  if (status === 'PASS') return { cls: 'adm-badge adm-badge--green', Icon: ShieldCheck, label: 'PASS' }
  if (status === 'WARNING') return { cls: 'adm-badge adm-badge--orange', Icon: AlertTriangle, label: 'WARNING' }
  if (status === 'FAIL') return { cls: 'adm-badge adm-badge--red', Icon: ShieldAlert, label: 'FAIL' }
  return { cls: 'adm-badge adm-badge--slate', Icon: CheckCircle2, label: 'NOT RUN' }
}

export default function EngineerQualityPanel({ groupId }) {
  const { t } = useLanguage()
  const {
    report, issues, severityFilter, loading, running, error,
    runCheck, changeSeverity, changePage,
  } = useEngineerQuality(groupId)
  const badge = statusBadge(report?.validation_status)
  const BadgeIcon = badge.Icon
  const totalPages = Math.max(1, Math.ceil((issues.total || 0) / (issues.page_size || 10)))

  return (
    <section className="admin-card" aria-label={t('Data Quality Audit')}>
      <div className="admin-card__header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <h3 className="admin-card__title" style={{ margin: 0 }}>{t('Data Quality Audit')}</h3>
          <span className={badge.cls} style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
            <BadgeIcon size={13} aria-hidden="true" />
            <span>{badge.label}</span>
          </span>
        </div>
        <button
          type="button"
          className="btn-secondary"
          onClick={runCheck}
          disabled={running || loading}
          style={{ minHeight: '36px' }}
        >
          <RefreshCw size={14} className={running ? 'animate-spin' : ''} aria-hidden="true" />
          <span>{running ? t('Auditing...') : t('Run Quality Audit')}</span>
        </button>
      </div>

      {error && (
        <p className="admin-notice admin-notice--error" role="alert" style={{ margin: '12px 24px' }}>
          {error}
        </p>
      )}

      {!report && !loading && (
        <p style={{ padding: '16px 24px', color: '#64748b', fontSize: '13px', margin: 0 }}>
          {t('Run a pre-normalization audit to inspect missing fields, CRS bounds, timestamp validity, duplicate (track_id, time) pairs, and speed outliers.')}
        </p>
      )}

      {report && (
        <div style={{ padding: '16px 24px', display: 'grid', gap: '16px' }}>
          <div className="de-normalization__metrics">
            <div><span>{t('Rows Audited')}</span><strong>{Number(report.total_rows || 0).toLocaleString()}</strong></div>
            <div><span>{t('Clean Row Ratio')}</span><strong>{report.clean_ratio ?? 0}%</strong></div>
            <div><span>{t('Errors')}</span><strong style={{ color: report.total_errors ? '#dc2626' : '#16a34a' }}>{Number(report.total_errors || 0).toLocaleString()}</strong></div>
            <div><span>{t('Warnings')}</span><strong style={{ color: report.total_warnings ? '#d97706' : '#16a34a' }}>{Number(report.total_warnings || 0).toLocaleString()}</strong></div>
          </div>

          {report.remediation_hints?.length > 0 && (
            <div role="status" style={{ background: '#fffbeb', border: '1px solid #fde68a', borderRadius: '10px', padding: '12px 16px' }}>
              <strong style={{ fontSize: '13px', color: '#92400e' }}>{t('Recommended Actions')}</strong>
              <ul style={{ margin: '6px 0 0', paddingLeft: '18px', fontSize: '13px', color: '#78350f' }}>
                {report.remediation_hints.map((hint, idx) => <li key={idx}>{hint}</li>)}
              </ul>
            </div>
          )}

          {report.total_errors > 0 || report.total_warnings > 0 ? (
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px', flexWrap: 'wrap', gap: '8px' }}>
                <strong style={{ fontSize: '13px', color: '#0f172a' }}>{t('Detected Issues')} ({issues.total})</strong>
                <select
                  className="admin-select"
                  aria-label={t('Filter issues by severity')}
                  value={severityFilter}
                  onChange={(e) => changeSeverity(e.target.value)}
                >
                  <option value="">{t('All severities')}</option>
                  <option value="error">{t('Errors only')}</option>
                  <option value="warning">{t('Warnings only')}</option>
                </select>
              </div>
              <div className="admin-table-scroll">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th>{t('Row')}</th>
                      <th>{t('Severity')}</th>
                      <th>{t('Type')}</th>
                      <th>{t('Column')}</th>
                      <th>{t('Message')}</th>
                      <th>{t('Observed')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {issues.items.map((item, idx) => (
                      <tr key={`${item.row_number}-${item.issue_type}-${idx}`}>
                        <td>{item.row_number}</td>
                        <td>
                          <span className={`adm-badge ${item.severity === 'error' ? 'adm-badge--red' : 'adm-badge--orange'}`}>
                            {item.severity}
                          </span>
                        </td>
                        <td><code>{item.issue_type}</code></td>
                        <td><code>{item.column_name || '—'}</code></td>
                        <td className="admin-wrap-cell">{item.message}</td>
                        <td>{item.observed_value || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {totalPages > 1 && (
                <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '8px', marginTop: '8px' }}>
                  <button type="button" className="btn-secondary" disabled={issues.page <= 1} onClick={() => changePage(issues.page - 1)} aria-label={t('Previous')}>
                    <ChevronLeft size={14} />
                  </button>
                  <span style={{ fontSize: '12px', color: '#475569' }}>{issues.page} / {totalPages}</span>
                  <button type="button" className="btn-secondary" disabled={issues.page >= totalPages} onClick={() => changePage(issues.page + 1)} aria-label={t('Next')}>
                    <ChevronRight size={14} />
                  </button>
                </div>
              )}
            </div>
          ) : null}
        </div>
      )}
    </section>
  )
}
