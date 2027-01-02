import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { BarChart3, ChevronDown, ChevronRight, Database, FlaskConical, FolderOpen, Layers, RefreshCw, Search, ShieldCheck, TrendingUp } from 'lucide-react'
import { useApprovedGroups, useGroupDatasets } from '../../../hooks/useScientistData'
import { useLanguage } from '../../../hooks/useLanguage'
import ScientistBackLink from '../components/ScientistBackLink'
import { isMayflyAssessmentGroup } from '../utils/mayflyAssessment'
import './ScientistApprovedDatasetsPage.css'

const isPneuma = (source) => ['pneuma', 'pneuam', 'pneuma uav swarm'].includes(source?.trim().toLowerCase())

export default function ScientistApprovedDatasetsPage() {
  const { groupId } = useParams()
  const { language } = useLanguage()
  const [search, setSearch] = useState('')
  const [expandedCollections, setExpandedCollections] = useState({})
  const { groups, isLoading: groupsLoading, error: groupsError, reload: reloadGroups } = useApprovedGroups()
  const { datasets, isLoading: datasetsLoading, error: datasetsError, reload: reloadDatasets } = useGroupDatasets(groupId)
  const group = groups.find((item) => item.group_id === groupId)
  const loading = groupId ? groupsLoading || datasetsLoading : groupsLoading
  const error = groupId ? groupsError || datasetsError : groupsError
  const datasetCollections = useMemo(() => {
    const query = search.trim().toLocaleLowerCase()
    const matchesSearch = (item) =>
      `${item.group_name || ''} ${item.source || ''} ${item.drone_id || ''}`.toLocaleLowerCase().includes(query)
    const pneumaBatches = groups.filter((item) =>
      // Batch 03 is stored with the historical source spelling 'pneuam'.
      isPneuma(item.source)
      && /^Batch (0[1-9]|10)$/i.test(item.group_name?.trim() || ''))
      .sort((left, right) => left.group_name.trim().localeCompare(right.group_name.trim(), undefined, { numeric: true }))
    const tumdotBatches = groups.filter((item) => item.source?.trim().toLowerCase() === 'tumdot-muc')

    return [
      { name: 'pNEUMA', total: pneumaBatches.length, batches: pneumaBatches.filter(matchesSearch) },
      { name: 'TUMDOT-MUC', total: tumdotBatches.length, batches: tumdotBatches.filter(matchesSearch) },
      ...['CityArtery', 'TUMDOT-ING', 'SWIFTraj-Yingtian', 'MnDOT Mayfly'].map((name) => {
        const batches = groups.filter((item) => item.source?.trim().toLowerCase() === name.toLowerCase())
          .sort((left, right) => (left.group_name || '').localeCompare(right.group_name || '', undefined, { numeric: true }))
        return { name, total: batches.length, batches: batches.filter(matchesSearch) }
      }),
    ].filter((collection) => collection.total > 0)
  }, [groups, search])
  const visibleCollections = datasetCollections.filter((collection) => collection.batches.length > 0)
  const visibleDatasets = useMemo(() => {
    const matching = datasets.filter((item) =>
      `${item.dataset_name} ${item.drone_id || ''}`.toLocaleLowerCase().includes(search.toLocaleLowerCase()))
    if (group?.source?.trim().toLowerCase() !== 'songdo') return matching
    return matching.sort((left, right) =>
      (left.recording_date || '9999-12-31').localeCompare(right.recording_date || '9999-12-31')
      || (left.drone_id || '').localeCompare(right.drone_id || '', undefined, { numeric: true })
      || left.dataset_name.localeCompare(right.dataset_name, undefined, { numeric: true }))
  }, [datasets, search, group?.source])

  return <div className="sci-page">
    <section className={groupId ? 'admin-card' : 'admin-card sci-catalog-header'}>
      <div className="admin-card__header"><div>
        {groupId && <ScientistBackLink to="/scientist/datasets">Tất cả batch</ScientistBackLink>}
        <h2 className="admin-card__title">{groupId ? group?.group_name || 'Dataset trong batch' : 'Tập dữ liệu đã duyệt'}</h2>
        <p className="admin-card__subtitle">{groupId ? 'Chọn dataset để xem các Recording Session.' : 'Chọn nguồn dữ liệu để xem các batch được cấp quyền.'}</p>
      </div><span className="sci-pill sci-pill--data">{groupId ? datasets.length + ' dataset' : datasetCollections.length + ' nguồn dữ liệu'}</span></div>
      <div className="sci-toolbar"><label className="sci-search"><Search size={16} />
        <input className="admin-input" type="search" value={search} onChange={(event) => setSearch(event.target.value)}
          placeholder={groupId ? 'Tìm dataset…' : 'Tìm nguồn dữ liệu hoặc batch…'} aria-label={groupId ? 'Tìm dataset' : 'Tìm nguồn dữ liệu hoặc batch'} />
      </label>
      {isPneuma(group?.source) && datasets.length > 0 && <Link className="sci-action-chip" to={`/scientist/datasets/groups/${groupId}/eda`}>
        <BarChart3 size={15} /> {language === 'vi' ? 'Phân tích EDA cả batch' : 'Batch EDA'}
      </Link>}
      <button type="button" className="btn-secondary" onClick={groupId ? reloadDatasets : reloadGroups} disabled={loading}><RefreshCw size={14} /> Làm mới</button></div>
    </section>

    {loading && <div className="sci-state"><div className="sci-spinner" /> Đang tải…</div>}
    {!loading && error && <div className="sci-state sci-state--error" role="alert">{error}</div>}
    {!loading && !error && groupId && !group && <div className="sci-state sci-state--error">Batch này không có trong danh sách được cấp quyền.</div>}
    {!loading && !error && (!groupId || group) && (!groupId ? visibleCollections.length === 0 : visibleDatasets.length === 0) &&
      <div className="sci-state">{search ? 'Không tìm thấy kết quả phù hợp.' : groupId ? 'Batch này chưa có dataset được duyệt.' : 'Bạn chưa được cấp quyền truy cập batch nào.'}</div>}

    {!loading && !error && !groupId && visibleCollections.length > 0 && <div className="sci-catalog-grid">{visibleCollections.map((collection) => {
      const expanded = Boolean(search.trim()) || Boolean(expandedCollections[collection.name])
      const showDatasets = collection.name === 'SWIFTraj-Yingtian'
      const panelId = `scientist-batches-${collection.name.toLowerCase()}`
      return <section key={collection.name} className="sci-catalog-source" data-expanded={expanded} aria-label={collection.name}>
        <h3 className="sci-collection-heading">
          <button className="sci-overview-row sci-collection-toggle" type="button" aria-expanded={expanded} aria-controls={panelId}
            disabled={Boolean(search.trim())}
            onClick={() => setExpandedCollections((current) => ({ ...current, [collection.name]: !current[collection.name] }))}>
            <span className="sci-catalog-source__icon"><Layers size={24} aria-hidden="true" /></span>
            <span className="sci-catalog-source__label">{collection.name}
              <small>{showDatasets
                ? collection.batches.reduce((total, batch) => total + batch.approved_datasets, 0) + ' dataset'
                : (search.trim() ? collection.batches.length + '/' : '') + collection.total + ' batch'}</small>
            </span>
            <span className="sci-catalog-source__arrow">
              {expanded ? <ChevronDown size={18} aria-hidden="true" /> : <ChevronRight size={18} aria-hidden="true" />}
            </span>
          </button>
        </h3>
      <div id={panelId} hidden={!expanded}>{expanded && (showDatasets
        ? collection.batches.map((batch) => <InlineApprovedDatasets key={batch.group_id} batch={batch} language={language} />)
        : <div className="sci-overview-list sci-hierarchy-list">
      {collection.batches.map((item) => <div key={item.group_id} className="sci-overview-row sci-hierarchy-button">
        <Link className="sci-overview-row__left sci-batch-main-link" to={`/scientist/datasets/groups/${item.group_id}`} onClick={() => setSearch('')}><span className="sci-overview-row__avatar"><FolderOpen size={22} /></span>
          <span className="sci-overview-row__info"><span className="sci-overview-row__title-line"><span className="sci-overview-row__name">{item.group_name || `Batch ${item.group_id.slice(0, 8)}`}</span>
            <span className="sci-pill sci-pill--approved"><ShieldCheck size={12} /> Đã duyệt</span></span>
            <span className="sci-overview-row__meta"><span className="sci-overview-row__meta-item"><Database size={13} /> {item.approved_datasets} dataset đã duyệt</span>
              <span className="sci-overview-row__meta-item"><Layers size={13} /> {item.source}</span></span>
          </span></Link><span className="sci-batch-actions">
            {['pNEUMA', 'TUMDOT-ING'].includes(collection.name) && <Link className="sci-action-chip" to={`/scientist/datasets/groups/${item.group_id}/eda`}>
              <BarChart3 size={15} /> {language === 'vi' ? 'Phân tích EDA' : 'EDA Analysis'}
            </Link>}
            <span className="sci-mode-switch">
              {isMayflyAssessmentGroup(item) ? <>
                <Link className="sci-mode-switch__btn sci-mode-switch__btn--train" to={`/scientist/datasets/groups/${item.group_id}/train`}><BarChart3 size={14} /> Đánh giá dữ liệu</Link>
                <Link className="sci-mode-switch__btn" to={`/scientist/datasets/groups/${item.group_id}/preprocessing`}>Kiểm tra tiền xử lý</Link>
                <Link className="sci-mode-switch__btn" to={`/scientist/datasets/groups/${item.group_id}/mayfly-temporal-aggregation`}>Tổng hợp theo thời gian</Link>
              </> : <DatasetModeLinks path={`/scientist/datasets/groups/${item.group_id}`} />}
            </span>
            <Link className="sci-action-chip sci-action-chip--primary" to={`/scientist/datasets/groups/${item.group_id}`} onClick={() => setSearch('')}>Xem datasets <ChevronRight size={15} /></Link>
          </span>
      </div>)}
      </div>)}</div>
    </section>
    })}</div>}

    {!loading && !error && groupId && group && visibleDatasets.length > 0 &&
      <ApprovedDatasetList datasets={visibleDatasets} groupId={groupId} source={group.source} language={language} />}
  </div>
}

function DatasetModeLinks({ path, query = '' }) {
  return <>
    <Link className="sci-mode-switch__btn sci-mode-switch__btn--train" to={path + '/train' + query}>
      <FlaskConical size={14} /> Huấn luyện
    </Link>
    <Link className="sci-mode-switch__btn sci-mode-switch__btn--predict" to={path + '/predict' + query}>
      <TrendingUp size={14} /> Dự báo
    </Link>
  </>
}

function ApprovedDatasetList({ datasets, groupId, source, language }) {
  const isYingtian = source?.trim().toLowerCase() === 'swiftraj-yingtian'
  return <div className="sci-overview-list sci-hierarchy-list">
      {datasets.map((item) => {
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
            {isYingtian && <span className="sci-mode-switch"><DatasetModeLinks path={sessionPath} query={groupQuery} /></span>}
            {!isPneuma(source) && <Link className="sci-action-chip" to={sessionPath + '/eda' + groupQuery}>
              <BarChart3 size={15} /> {language === 'vi' ? 'Phân tích EDA' : 'EDA Analysis'}
            </Link>}
            <Link className="sci-action-chip sci-action-chip--primary" to={sessionPath + groupQuery}>
              Xem sessions <ChevronRight size={15} />
            </Link>
          </div>
        </div>
      })}
    </div>
}

function InlineApprovedDatasets({ batch, language }) {
  const { datasets, isLoading, error } = useGroupDatasets(batch.group_id)
  if (isLoading) return <p role="status">?ang t?i danh s?ch dataset?</p>
  if (error) return <p role="alert">{error}</p>
  if (!datasets.length) return <p>Batch n?y ch?a c? dataset ???c duy?t.</p>
  return <ApprovedDatasetList datasets={datasets} groupId={batch.group_id} source={batch.source} language={language} />
}
