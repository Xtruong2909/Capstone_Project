import { useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle2, Globe, Sparkles, XCircle } from 'lucide-react'
import { useLanguage } from '../../../hooks/useLanguage'
import { EngineerFeedback, EngineerHeader, EngineerState } from './EngineerUi'

const DEFAULT_CANONICAL_OPTIONS = [
  'track_id', 'vehicle_type', 'time', 'lat', 'lon', 'x', 'y', 'z',
  'speed', 'avg_speed', 'traveled_d', 'lon_acc', 'lat_acc', 'heading', 'length', 'width',
]

const TIMEZONE_OPTIONS = [
  'UTC',
  'Asia/Ho_Chi_Minh',
  'Europe/Athens',
  'Europe/Berlin',
  'Europe/London',
  'Asia/Bangkok',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Asia/Shanghai',
  'America/New_York',
  'America/Chicago',
  'America/Los_Angeles',
]

function computeReadiness(columns, values, config) {
  const finalNames = new Set(
    columns.map((col) => (values[col.source_column]?.trim() || col.source_column).toLowerCase()),
  )
  const hasAny = (...names) => names.some((n) => finalNames.has(n))
  const hasTrack = hasAny('track_id', 'vehicle_id', 'veh_id', 'object_id', 'agent_id')
  const hasTime = hasAny('time', 'timestamp', 'timestamp_ms', 'datetime', 'frame')
  const hasCoords = config.coordinate_system === 'local_meters'
    ? (hasAny('x', 'translation_x', 'xcenter') && hasAny('y', 'translation_y', 'ycenter'))
    : (hasAny('lat', 'latitude') && hasAny('lon', 'lng', 'longitude'))
  const hasSpeed = hasAny('speed', 'velocity', 'avg_speed')
    || Boolean(config.velocity_x_column && config.velocity_y_column)
  const hasType = hasAny('vehicle_type', 'type', 'class', 'category')
  return { hasTrack, hasTime, hasCoords, hasSpeed, hasType }
}

function MappingForm({ data, save, mutation, busy, onDirty }) {
  const { t } = useLanguage()
  const [values, setValues] = useState(() =>
    Object.fromEntries((data.mappings || []).map((item) => [item.source_column, item.target_column])),
  )
  const [config, setConfig] = useState(() => ({
    timezone: data.config?.timezone || data.suggested_config?.timezone || 'UTC',
    coordinate_system: data.config?.coordinate_system || data.suggested_config?.coordinate_system || 'wgs84',
    source_speed_unit: data.config?.source_speed_unit || data.suggested_config?.source_speed_unit || 'km/h',
    source_time_unit: data.config?.source_time_unit || data.suggested_config?.source_time_unit || 'auto',
    frame_rate_fps: data.config?.frame_rate_fps ?? data.suggested_config?.frame_rate_fps ?? '',
    velocity_x_column: data.config?.velocity_x_column || data.suggested_config?.velocity_x_column || '',
    velocity_y_column: data.config?.velocity_y_column || data.suggested_config?.velocity_y_column || '',
    preserve_extra_columns: data.config?.preserve_extra_columns ?? data.suggested_config?.preserve_extra_columns ?? true,
  }))

  const canonicalOptions = useMemo(() => {
    const fromApi = (data.canonical_fields || []).map((field) => field.name)
    return fromApi.length ? fromApi : DEFAULT_CANONICAL_OPTIONS
  }, [data.canonical_fields])

  const readiness = useMemo(
    () => computeReadiness(data.columns || [], values, config),
    [data.columns, values, config],
  )

  const suggestedCount = useMemo(
    () => (data.columns || []).filter((col) => col.suggested_column).length,
    [data.columns],
  )

  const applySuggestions = () => {
    const next = { ...values }
    for (const col of data.columns || []) {
      if (col.suggested_column) {
        next[col.source_column] = col.suggested_column
      }
    }
    setValues(next)
    if (data.suggested_config) {
      setConfig({
        timezone: data.suggested_config.timezone || config.timezone,
        coordinate_system: data.suggested_config.coordinate_system || config.coordinate_system,
        source_speed_unit: data.suggested_config.source_speed_unit || config.source_speed_unit,
        source_time_unit: data.suggested_config.source_time_unit || config.source_time_unit,
        frame_rate_fps: data.suggested_config.frame_rate_fps ?? '',
        velocity_x_column: data.suggested_config.velocity_x_column || '',
        velocity_y_column: data.suggested_config.velocity_y_column || '',
        preserve_extra_columns: data.suggested_config.preserve_extra_columns ?? true,
      })
    }
    onDirty()
  }

  const updateConfig = (field, value) => {
    setConfig((prev) => ({ ...prev, [field]: value }))
    onDirty()
  }

  const handleSubmit = (event) => {
    event.preventDefault()
    const payloadMappings = data.columns.map((column) => ({
      source_column: column.source_column,
      target_column: values[column.source_column]?.trim() || null,
    }))
    const payloadConfig = {
      timezone: (config.timezone || 'UTC').trim(),
      coordinate_system: config.coordinate_system,
      source_speed_unit: config.source_speed_unit,
      source_time_unit: config.source_time_unit,
      frame_rate_fps: config.source_time_unit === 'frame' && config.frame_rate_fps
        ? Number(config.frame_rate_fps)
        : null,
      velocity_x_column: config.velocity_x_column || null,
      velocity_y_column: config.velocity_y_column || null,
      preserve_extra_columns: Boolean(config.preserve_extra_columns),
    }
    save(payloadMappings, payloadConfig)
  }

  const columnNames = (data.columns || []).map((c) => c.source_column)
  const checkItems = [
    { key: 'track_id', label: 'track_id', ok: readiness.hasTrack, required: true },
    { key: 'time', label: 'time', ok: readiness.hasTime, required: true },
    {
      key: 'coords',
      label: config.coordinate_system === 'local_meters' ? 'x / y (m)' : 'lat / lon',
      ok: readiness.hasCoords,
      required: true,
    },
    { key: 'speed', label: 'speed (→ km/h)', ok: readiness.hasSpeed, required: false },
    { key: 'vehicle_type', label: 'vehicle_type', ok: readiness.hasType, required: false },
  ]

  return (
    <form onSubmit={handleSubmit}>
      <div className="de-summary" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
          <span>{data.dataset_count} {t('Datasets')}</span>
          <span>{data.session_count} {t('Sessions')}</span>
          {data.detected_layout && (
            <span className="adm-badge adm-badge--blue">{data.detected_layout}</span>
          )}
        </div>
        {suggestedCount > 0 && (
          <button
            type="button"
            className="btn-secondary"
            disabled={busy || mutation.busy}
            onClick={applySuggestions}
            style={{ minHeight: '36px' }}
          >
            <Sparkles size={15} aria-hidden="true" />
            <span>{t('Auto-Suggest Canonical')} ({suggestedCount})</span>
          </button>
        )}
      </div>

      {/* Canonical Readiness Checklist */}
      <div
        role="region"
        aria-label={t('Canonical readiness checklist')}
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '8px',
          padding: '12px 24px',
          borderBottom: '1px solid #e2e8f0',
          background: '#f8fafc',
        }}
      >
        {checkItems.map((item) => (
          <span
            key={item.key}
            className={`adm-badge ${item.ok ? 'adm-badge--green' : item.required ? 'adm-badge--red' : 'adm-badge--orange'}`}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
          >
            {item.ok ? <CheckCircle2 size={13} aria-hidden="true" />
              : item.required ? <XCircle size={13} aria-hidden="true" />
                : <AlertTriangle size={13} aria-hidden="true" />}
            <span>{item.label}{item.required ? ' *' : ''}</span>
          </span>
        ))}
      </div>

      {/* Semantic Normalization Config */}
      <div
        style={{
          padding: '16px 24px',
          borderBottom: '1px solid #e2e8f0',
          background: '#fafbfc',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '12px' }}>
          <Globe size={16} style={{ color: '#2563eb' }} aria-hidden="true" />
          <strong style={{ fontSize: '14px', color: '#0f172a' }}>
            {t('Semantic Normalization Settings (Canonical Parquet v2)')}
          </strong>
        </div>
        <div className="de-form-grid">
          <label className="form-field">
            <span>{t('Timezone (IANA)')}</span>
            <input
              list="canonical-tz-list"
              className="admin-input"
              value={config.timezone}
              disabled={busy || mutation.busy}
              onChange={(e) => updateConfig('timezone', e.target.value)}
              placeholder="Asia/Ho_Chi_Minh"
            />
            <datalist id="canonical-tz-list">
              {TIMEZONE_OPTIONS.map((tz) => <option key={tz} value={tz} />)}
            </datalist>
          </label>

          <label className="form-field">
            <span>{t('Coordinate System')}</span>
            <select
              className="admin-input"
              value={config.coordinate_system}
              disabled={busy || mutation.busy}
              onChange={(e) => updateConfig('coordinate_system', e.target.value)}
            >
              <option value="wgs84">WGS84 (lat / lon deg)</option>
              <option value="local_meters">Local Cartesian (x / y meters)</option>
            </select>
          </label>

          <label className="form-field">
            <span>{t('Source Speed Unit (→ km/h)')}</span>
            <select
              className="admin-input"
              value={config.source_speed_unit}
              disabled={busy || mutation.busy}
              onChange={(e) => updateConfig('source_speed_unit', e.target.value)}
            >
              <option value="km/h">km/h</option>
              <option value="m/s">m/s (× 3.6)</option>
              <option value="mph">mph (× 1.609)</option>
              <option value="ft/s">ft/s (× 1.097)</option>
              <option value="derived_ms">Derived from vx, vy (m/s → km/h)</option>
              <option value="derived_kmh">Derived from vx, vy (km/h)</option>
            </select>
          </label>

          <label className="form-field">
            <span>{t('Source Time Unit (→ seconds)')}</span>
            <select
              className="admin-input"
              value={config.source_time_unit}
              disabled={busy || mutation.busy}
              onChange={(e) => updateConfig('source_time_unit', e.target.value)}
            >
              <option value="auto">Auto-detect</option>
              <option value="seconds">Seconds</option>
              <option value="milliseconds">Milliseconds (÷ 1000)</option>
              <option value="microseconds">Microseconds</option>
              <option value="nanoseconds">Nanoseconds</option>
              <option value="frame">Frame index (÷ FPS)</option>
              <option value="iso">ISO-8601 datetime</option>
            </select>
          </label>

          {config.source_time_unit === 'frame' && (
            <label className="form-field">
              <span>{t('Frame Rate (FPS)')}</span>
              <input
                type="number"
                step="0.1"
                min="0.1"
                className="admin-input"
                value={config.frame_rate_fps}
                disabled={busy || mutation.busy}
                onChange={(e) => updateConfig('frame_rate_fps', e.target.value)}
                placeholder="25"
              />
            </label>
          )}

          {(config.source_speed_unit === 'derived_ms' || config.source_speed_unit === 'derived_kmh') && (
            <>
              <label className="form-field">
                <span>{t('Velocity X Column')}</span>
                <select
                  className="admin-input"
                  value={config.velocity_x_column}
                  disabled={busy || mutation.busy}
                  onChange={(e) => updateConfig('velocity_x_column', e.target.value)}
                >
                  <option value="">—</option>
                  {columnNames.map((name) => <option key={name} value={name}>{name}</option>)}
                </select>
              </label>
              <label className="form-field">
                <span>{t('Velocity Y Column')}</span>
                <select
                  className="admin-input"
                  value={config.velocity_y_column}
                  disabled={busy || mutation.busy}
                  onChange={(e) => updateConfig('velocity_y_column', e.target.value)}
                >
                  <option value="">—</option>
                  {columnNames.map((name) => <option key={name} value={name}>{name}</option>)}
                </select>
              </label>
            </>
          )}
        </div>
      </div>

      <EngineerFeedback mutation={mutation} />

      <datalist id="canonical-target-options">
        {canonicalOptions.map((name) => <option key={name} value={name} />)}
      </datalist>

      <div className="admin-table-scroll">
        <table className="admin-table">
          <thead>
            <tr>
              <th>{t('Source Column')}</th>
              <th>{t('Type')}</th>
              <th>{t('Samples')}</th>
              <th>{t('Target Column')}</th>
              <th>{t('Suggestion')}</th>
            </tr>
          </thead>
          <tbody>
            {data.columns.map((column) => (
              <tr key={column.source_column}>
                <td><code>{column.source_column}</code></td>
                <td>{column.data_type}</td>
                <td style={{ fontSize: '12px', color: '#475569', maxWidth: '180px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {column.sample_values?.length ? column.sample_values.join(', ') : '—'}
                </td>
                <td>
                  <input
                    list="canonical-target-options"
                    className="admin-input"
                    aria-label={column.source_column}
                    value={values[column.source_column] || ''}
                    placeholder={column.suggested_column || column.source_column}
                    pattern="[A-Za-z][A-Za-z0-9_]*"
                    maxLength={128}
                    disabled={busy || mutation.busy}
                    onChange={(event) => {
                      setValues({ ...values, [column.source_column]: event.target.value })
                      onDirty()
                    }}
                  />
                </td>
                <td>
                  {column.suggested_column ? (
                    <span className="adm-badge adm-badge--green" title={column.suggestion_reason || ''}>
                      {column.suggested_column} ({Math.round((column.suggestion_confidence || 0) * 100)}%)
                    </span>
                  ) : (
                    <span style={{ color: '#94a3b8', fontSize: '12px' }}>—</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="de-form">
        <button className="btn-action btn-action--primary" disabled={busy || mutation.busy}>
          {t('Save and Continue')}
        </button>
      </div>
    </form>
  )
}

export default function EngineerMapping({ mapping, busy, onDirty }) {
  const { resource, mutation, save } = mapping
  return (
    <section className="admin-card">
      <EngineerHeader title="Standardize Column Names" />
      <EngineerState resource={resource}>
        {resource.data && (
          <MappingForm
            key={JSON.stringify({ m: resource.data.mappings, c: resource.data.config, cols: resource.data.columns?.map((x) => x.source_column) })}
            data={resource.data}
            save={save}
            mutation={mutation}
            busy={busy}
            onDirty={onDirty}
          />
        )}
      </EngineerState>
    </section>
  )
}
