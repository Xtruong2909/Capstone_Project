import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { BarChart3, ChevronRight, Database, FlaskConical, FolderOpen, Globe, Layers, MapPin, RefreshCw, Search, ShieldCheck, TrendingUp } from 'lucide-react'
import { useApprovedGroups, useGroupDatasets } from '../../../hooks/useScientistData'
import { useLanguage } from '../../../hooks/useLanguage'
import ScientistBackLink from '../components/ScientistBackLink'

export default function ScientistApprovedDatasetsPage() {
  const { groupId } = useParams()
  const { language } = useLanguage()
  const [search, setSearch] = useState('')
  const { groups, isLoading: groupsLoading, error: groupsError, reload: reloadGroups } = useApprovedGroups()
  const { datasets, isLoading: datasetsLoading, error: datasetsError, reload: reloadDatasets } = useGroupDatasets(groupId)
  const group = groups.find((item) => item.group_id === groupId)
  const loading = groupId ? groupsLoading || datasetsLoading : groupsLoading
  const error = groupId ? groupsError || datasetsError : groupsError
  const datasetCollections = useMemo(() => {
    const query = search.trim().toLocaleLowerCase()
    const matchesSearch = (item) =>
      `${item.group_name || ''} ${item.source || ''} ${item.drone_id || ''} ${item.timezone || ''}`
        .toLocaleLowerCase().includes(query)

    const grouped = new Map()
    for (const item of groups) {
      const rawSource = (item.source || '').trim()
      const lower = rawSource.toLowerCase()
      // Normalize the historical 'pneuam' typo in Batch 03 into the pNEUMA collection.
      const label = ['pneuma', 'pneuam'].includes(lower)
        ? 'pNEUMA'
        : lower === 'tumdot-muc'
          ? 'TUMDOT-MUC'
          : (rawSource || 'Custom Trajectory Datasets')
      if (!grouped.has(label)) grouped.set(label, [])
      grouped.get(label).push(item)
    }

    return [...grouped.entries()]
      .sort(([left], [right]) => {
        if (left === 'pNEUMA') return -1
        if (right === 'pNEUMA') return 1
        if (left === 'TUMDOT-MUC') return -1
        if (right === 'TUMDOT-MUC') return 1
        return left.localeCompare(right, undefined, { numeric: true })
      })
      .map(([name, items]) => {
        const sorted = [...items].sort((a, b) =>
          (a.group_name || '').trim().localeCompare((b.group_name || '').trim(), undefined, { numeric: true }),
        )
        return { name, total: sorted.length, batches: sorted.filter(matchesSearch) }
      })
      .filter((collection) => collection.total > 0)
  }, [groups, search])
  const visibleCollections = datasetCollections.filter((collection) => collection.batches.length > 0)
  const visibleDatasets = useMemo(() => datasets.filter((item) =>
    `${item.dataset_name} ${item.drone_id || ''}`.toLocaleLowerCase().includes(search.toLocaleLowerCase())), [datasets, search])

  return <div className="sci-page">
    <section className="admin-card">
      <div className="admin-card__header"><div>
        {groupId && <ScientistBackLink to="/scientist/datasets">Tất cả batch</ScientistBackLink>}
        <h2 className="admin-card__title">{groupId ? group?.group_name || 'Dataset trong batch' : 'Các batch đã được phê duyệt'}</h2>
        <p className="admin-card__subtitle">{groupId ? 'Chọn dataset để xem các Recording Session.' : 'Chọn một batch để xem các dataset đã được duyệt.'}</p>
      </div><span className="sci-pill sci-pill--data">{groupId ? datasets.length : datasetCollections.length} dataset</span></div>
      <div className="sci-toolbar"><label className="sci-search"><Search size={16} />
        <input className="admin-input" type="search" value={search} onChange={(event) => setSearch(event.target.value)}
          placeholder={groupId ? 'Tìm dataset…' : 'Tìm batch…'} aria-label={groupId ? 'Tìm dataset' : 'Tìm batch'} />
      </label><button type="button" className="btn-secondary" onClick={groupId ? reloadDatasets : reloadGroups} disabled={loading}><RefreshCw size={14} /> Làm mới</button></div>
    </section>

    {loading && <div className="sci-state"><div className="sci-spinner" /> Đang tải…</div>}
    {!loading && error && <div className="sci-state sci-state--error" role="alert">{error}</div>}
    {!loading && !error && groupId && !group && <div className="sci-state sci-state--error">Batch này không có trong danh sách được cấp quyền.</div>}
    {!loading && !error && (!groupId || group) && (!groupId ? visibleCollections.length === 0 : visibleDatasets.length === 0) &&
      <div className="sci-state">{search ? 'Không tìm thấy kết quả phù hợp.' : groupId ? 'Batch này chưa có dataset được duyệt.' : 'Bạn chưa được cấp quyền truy cập batch nào.'}</div>}

    {!loading && !error && !groupId && visibleCollections.map((collection) => <section key={collection.name} aria-label={collection.name}>
      <div className="admin-card__header">
        <h3 className="admin-card__title">{collection.name}</h3>
        {collection.name === 'pNEUMA' && <span className="sci-pill sci-pill--data">{collection.total} batch</span>}
      </div>
      <div className="sci-overview-list sci-hierarchy-list">
      {collection.batches.map((item) => <div key={item.group_id} className="sci-overview-row sci-hierarchy-button">
        <Link className="sci-overview-row__left sci-batch-main-link" to={`/scientist/datasets/groups/${item.group_id}`} onClick={() => setSearch('')}><span className="sci-overview-row__avatar"><FolderOpen size={22} /></span>
          <span className="sci-overview-row__info"><span className="sci-overview-row__title-line"><span className="sci-overview-row__name">{item.group_name || `Batch ${item.group_id.slice(0, 8)}`}</span>
            <span className="sci-pill sci-pill--approved"><ShieldCheck size={12} /> Đã duyệt</span></span>
            <span className="sci-overview-row__meta"><span className="sci-overview-row__meta-item"><Database size={13} /> {item.approved_datasets} dataset đã duyệt</span>
              <span className="sci-overview-row__meta-item"><Layers size={13} /> {item.source}</span>
              {item.timezone && <span className="sci-overview-row__meta-item"><Globe size={13} /> {item.timezone}</span>}
              {item.coordinate_system && <span className="sci-overview-row__meta-item"><MapPin size={13} /> {item.coordinate_system === 'local_meters' ? 'Local (m)' : 'WGS84'}</span>}</span>
          </span></Link><span className="sci-batch-actions">
            <span className="sci-mode-switch">
              <Link className="sci-mode-switch__btn sci-mode-switch__btn--train" to={`/scientist/datasets/groups/${item.group_id}/train`}><FlaskConical size={14} /> Huấn luyện</Link>
              <Link className="sci-mode-switch__btn sci-mode-switch__btn--predict" to={`/scientist/datasets/groups/${item.group_id}/predict`}><TrendingUp size={14} /> Dự báo</Link>
            </span>
            <Link className="sci-action-chip sci-action-chip--primary" to={`/scientist/datasets/groups/${item.group_id}`} onClick={() => setSearch('')}>Xem datasets <ChevronRight size={15} /></Link>
          </span>
      </div>)}
      </div>
    </section>)}

    {!loading && !error && groupId && group && visibleDatasets.length > 0 && <div className="sci-overview-list sci-hierarchy-list">
      {visibleDatasets.map((item) => {
        const sessionPath = `/scientist/datasets/${item.dataset_id}/files/${item.file_id}`
        const groupQuery = `?groupId=${encodeURIComponent(groupId)}`
        return <div key={item.file_id} className="sci-overview-row sci-hierarchy-button">
          <Link className="sci-overview-row__left sci-batch-main-link" to={sessionPath + groupQuery}>
            <span className="sci-overview-row__avatar"><Database size={22} /></span>
            <span className="sci-overview-row__info"><span className="sci-overview-row__name">{item.dataset_name}</span>
              <span className="sci-overview-row__meta"><span className="sci-overview-row__meta-item">{item.total_sessions} session</span>
                <span className="sci-overview-row__meta-item">{item.recording_date || 'Chưa có ngày ghi hình'}</span></span>
            </span>
          </Link>
          <div className="sci-dataset-card__actions">
            <Link className="sci-action-chip" to={sessionPath + '/eda' + groupQuery}>
              <BarChart3 size={15} /> {language === 'vi' ? 'Phân tích EDA' : 'EDA Analysis'}
            </Link>
            <Link className="sci-action-chip sci-action-chip--primary" to={sessionPath + groupQuery}>
              Xem sessions <ChevronRight size={15} />
            </Link>
          </div>
        </div>
      })}
    </div>}
  </div>
}

