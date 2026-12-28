import { useEffect, useMemo, useState } from 'react'
import {
  AlertCircle,
  ArrowDownRight,
  ArrowLeftRight,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Database,
  GitBranch,
  Layers3,
  LoaderCircle,
  RefreshCcw,
  Search,
  ShieldCheck,
  Sparkles,
  Table2,
  Workflow,
} from 'lucide-react'
import { RecordedComparison } from './components/RecordedComparison'
import { BusinessClarificationEditor } from './components/BusinessClarificationEditor'
import { LivePlanningWorkspace } from './components/LivePlanningWorkspace'
import { ValidationWorkspace } from './components/ValidationWorkspace'
import { MigrateWorkspace } from './components/MigrateWorkspace'
import { VerifyWorkspace } from './components/VerifyWorkspace'
import { api } from './lib/api'
import type {
  DatabaseSchema,
  DiscoveryResponse,
  TableMapping,
  TableSchema,
  TraditionalPlanningResponse,
} from './lib/api'
import './App.css'

type WorkspaceView = 'discover' | 'map' | 'validate' | 'migrate' | 'verify'
type MappingMode = 'traditional' | 'ai' | 'compare' | 'live'
type DatabaseSide = 'source' | 'target'

const numberFormatter = new Intl.NumberFormat('en-US')
const percent = (score: number) => `${Math.round(score * 100)}%`
const stages: Record<WorkspaceView, { title: string; eyebrow: string; description: string; name: string }> = {
  discover: { title: 'Understand your data.', eyebrow: '01 DISCOVER', name: 'Discover', description: 'Explore live schema structures before planning the migration.' },
  map: { title: 'Review the mappings.', eyebrow: '02 MAP', name: 'Map', description: 'Review conventional rankings, recorded experiments, or optional live AI proposals.' },
  validate: { title: 'Validate your candidate.', eyebrow: '03 VALIDATE', name: 'Validate', description: 'Review mappings, compile an unapproved candidate, and validate its preserved archive with a read-only dry run.' },
  migrate: { title: 'Migrate with safeguards.', eyebrow: '04 MIGRATE', name: 'Migrate', description: 'Inspect the isolated database, review the current plan, and require explicit human approval before any write.' },
  verify: { title: 'Verify persisted data.', eyebrow: '05 VERIFY', name: 'Verify', description: 'Independently compare actual PostgreSQL records and financial balances with source-derived expectations.' },
}


function DatabasePanel({
  title,
  subtitle,
  database,
  side,
  selected,
  onSelect,
  filter,
}: {
  title: string
  subtitle: string
  database: DatabaseSchema
  side: DatabaseSide
  selected: string | null
  onSelect: (side: DatabaseSide, name: string) => void
  filter: string
}) {
  const visible = database.tables.filter((table) =>
    table.name.toLowerCase().includes(filter.toLowerCase()),
  )
  const total = database.tables.reduce((sum, table) => sum + (table.row_count ?? 0), 0)

  return (
    <section className={`db-panel ${side}`} aria-label={`${title} schema`}>
      <div className="db-head">
        <div className="db-symbol"><Database size={19} /></div>
        <div className="db-identity">
          <span className="micro-label">{subtitle}</span>
          <h3>{title}</h3>
          <span className="subtle">{database.dialect} database</span>
        </div>
        <span className="connection-label"><span className="online-dot" /> Connected</span>
      </div>
      <div className="db-stats">
        <div><strong>{numberFormatter.format(total)}</strong><span>records</span></div>
        <div><strong>{database.table_count}</strong><span>tables</span></div>
        <div><strong>{database.tables.reduce((n, t) => n + t.columns.length, 0)}</strong><span>fields</span></div>
      </div>
      <div className="catalog-heading"><span>TABLES</span><span>{visible.length} displayed</span></div>
      <div className="table-list">
        {visible.map((table) => (
          <button
            type="button"
            className={`table-choice ${selected === table.name ? 'active' : ''}`}
            key={table.name}
            onClick={() => onSelect(side, table.name)}
            aria-pressed={selected === table.name}
          >
            <Table2 size={15} aria-hidden="true" />
            <span className="table-name">{table.name}</span>
            <span className="table-count">{table.row_count === null ? '—' : numberFormatter.format(table.row_count)}</span>
            <ChevronRight size={15} aria-hidden="true" />
          </button>
        ))}
        {visible.length === 0 && <p className="empty">No matching tables.</p>}
      </div>
    </section>
  )
}

function TableDetails({ table, side }: { table: TableSchema; side: DatabaseSide }) {
  const foreignColumns = new Set(table.foreign_keys.flatMap((key) => key.columns))
  return (
    <section className="details-panel" aria-label={`${table.name} columns`}>
      <div className="section-heading">
        <div>
          <span className="micro-label">{side === 'source' ? 'SOURCE TABLE' : 'DESTINATION TABLE'}</span>
          <h3>{table.name}</h3>
        </div>
        <span className="surface-pill">{table.columns.length} fields</span>
      </div>
      <div className="columns-table" role="table" aria-label="Table fields">
        <div className="field-row field-header" role="row"><span>FIELD</span><span>TYPE</span><span>KEY</span></div>
        {table.columns.map((column) => (
          <div className="field-row" role="row" key={column.name}>
            <span className="mono name-cell" title={column.name}>{column.name}</span>
            <span className="mono field-type" title={column.type}>{column.type}</span>
            <span className="field-keys">
              {table.primary_key.includes(column.name) && <span className="key-label pk">PK</span>}
              {foreignColumns.has(column.name) && <span className="key-label fk">FK</span>}
              {!table.primary_key.includes(column.name) && !foreignColumns.has(column.name) && <span className="subtle">—</span>}
            </span>
          </div>
        ))}
      </div>
      <p className="details-footer"><GitBranch size={14} /> {table.foreign_keys.length} foreign-key relationships · Read-only schema metadata</p>
    </section>
  )
}

function MappingReview({ mappings, selected, onSelected }: {
  mappings: TableMapping[]
  selected: string | null
  onSelected: (value: string) => void
}) {
  const current = mappings.find((item) => item.target_table === selected) ?? mappings[0]
  const top = current?.candidates[0]

  return (
    <div className="mapping-layout">
      <section className="mapping-list" aria-label="Destination mapping candidates">
        <div className="mapping-list-heading">TARGET TABLES <span>{mappings.length}</span></div>
        {mappings.map((item) => (
          <button
            key={item.target_table}
            type="button"
            className={`mapping-choice ${item.target_table === current?.target_table ? 'active' : ''}`}
            onClick={() => onSelected(item.target_table)}
          >
            <span className="mapping-choice-title">{item.target_table}</span>
            <span className="mapping-choice-sub">Top candidate: {item.candidates[0]?.source_table ?? 'None'}</span>
            <span className="mapping-score">{item.candidates[0] ? percent(item.candidates[0].score) : '—'}</span>
          </button>
        ))}
      </section>
      <section className="mapping-detail">
        {current && top ? (
          <>
            <div className="section-heading"><div><span className="micro-label">REVIEW SUGGESTION</span><h3>{current.target_table}</h3></div><span className="warning-pill">Needs review</span></div>
            <div className="mapping-connection">
              <div><small>PROPOSED SOURCE</small><strong>{top.source_table}</strong></div>
              <ArrowRight size={22} aria-hidden="true" />
              <div><small>DESTINATION</small><strong>{current.target_table}</strong></div>
            </div>
            <div className="confidence-row"><span>Heuristic similarity score</span><strong>{percent(top.score)}</strong></div>
            <div className="score-track"><div style={{ width: percent(top.score) }} /></div>
            <div className="mapping-columns"><div className="field-row field-header"><span>TARGET FIELD</span><span>TOP SOURCE FIELD</span><span>SCORE</span></div>
              {top.columns.map((field) => (
                <div className="field-row" key={field.target_column}>
                  <span className="mono name-cell">{field.target_column}</span>
                  <span className="mono name-cell">{field.candidates[0]?.source_column ?? '—'}</span>
                  <span className="field-score">{field.candidates[0] ? percent(field.candidates[0].score) : '—'}</span>
                </div>
              ))}
            </div>
            <div className="review-note"><AlertCircle size={17} /><p>These are similarity-ranked candidates, not an approved or executable migration plan. Mapping correctness and transformation rules still require independent review.</p></div>
          </>
        ) : <p className="empty">No candidate mappings available.</p>}
      </section>
    </div>
  )
}

function App() {
  const [view, setView] = useState<WorkspaceView>('discover')
  const [data, setData] = useState<DiscoveryResponse | null>(null)
  const [planning, setPlanning] = useState<TraditionalPlanningResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refresh, setRefresh] = useState(0)
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<{ side: DatabaseSide; name: string } | null>(null)
  const [selectedMapping, setSelectedMapping] = useState<string | null>(null)
  const [mappingMode, setMappingMode] = useState<MappingMode>('traditional')
  const [clarificationOpen, setClarificationOpen] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([api.schemas(controller.signal), api.traditional(controller.signal)])
      .then(([schemas, candidates]) => {
        if (controller.signal.aborted) return
        setData(schemas)
        setPlanning(candidates)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return
        setError(cause instanceof Error ? cause.message : 'Unable to load migration workspace')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [refresh])

  const detailTable = useMemo(() => {
    if (!data || !selected) return null
    return data[selected.side].tables.find((table) => table.name === selected.name) ?? null
  }, [data, selected])

  function reload() {
    setLoading(true)
    setError(null)
    setRefresh((value) => value + 1)
  }

  const recordCount = (side: DatabaseSide) =>
    data?.[side].tables.reduce((sum, table) => sum + (table.row_count ?? 0), 0) ?? 0

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Layers3 size={21} /></div><span>migrato<span className="brand-period">.</span></span></div>
        <div className="workspace-label">WORKSPACE</div>
        <div className="workspace-project"><span className="project-avatar">P</span><div><strong>Parking migration</strong><small>Synthetic demonstration</small></div><ChevronDown size={15} /></div>
        <div className="sidebar-section-label">MIGRATION FLOW</div>
        <nav aria-label="Migration stages" className="sidebar-nav">
          <button className={view === 'discover' ? 'nav-active' : ''} onClick={() => setView('discover')} type="button"><Database size={17} /> Discover <span className="nav-index">01</span></button>
          <button className={view === 'map' ? 'nav-active' : ''} onClick={() => setView('map')} type="button"><Workflow size={17} /> Map <span className="nav-index">02</span></button>
          <button className={view === 'validate' ? 'nav-active' : ''} onClick={() => setView('validate')} type="button" aria-label="Validate"><ShieldCheck size={17} /> Validate <span className="nav-index">03</span></button>
          <button className={view === 'migrate' ? 'nav-active' : ''} onClick={() => setView('migrate')} type="button"><ArrowLeftRight size={17} /> Migrate <span className="nav-index">04</span></button>
          <button className={view === 'verify' ? 'nav-active' : ''} onClick={() => setView('verify')} type="button"><CheckCircle2 size={17} /> Verify <span className="nav-index">05</span></button>
        </nav>
        <div className="sidebar-bottom"><div className="environment"><span className="online-dot" /><span>Local environment</span></div><div className="sidebar-footnote"><ShieldCheck size={14} /> Writes require explicit operator authorization</div></div>
      </aside>

      <main className="main-area">
        <header className="topbar"><div className="breadcrumb">Workspace <ChevronRight size={14} /> Parking migration <ChevronRight size={14} /> <strong>{stages[view].name}</strong></div><span className="topbar-mode"><ShieldCheck size={15} /> Local synthetic demo · backend-gated writes</span></header>
        <div className="content">
          <div className="intro">
            <div><div className="eyebrow"><span className="eyebrow-line" /> MIGRATION WORKSPACE / {stages[view].eyebrow}</div><h1>{stages[view].title}</h1><p>{stages[view].description}</p></div>
            {(view === 'discover' || view === 'map') && <button className="outline-button" type="button" onClick={reload} disabled={loading}><RefreshCcw size={16} className={loading ? 'spin' : ''} /> Refresh data</button>}
          </div>

          {error && <div className="error-banner" role="alert"><AlertCircle size={18} /><span>{error}. Confirm FastAPI is available on port 8000.</span><button type="button" onClick={reload}>Retry</button></div>}
          {loading && (view === 'discover' || view === 'map') && <div className="loading-state" role="status"><LoaderCircle className="spin" size={26} /><p>Connecting to your migration workspace…</p></div>}
          {!loading && !data && !error && <div className="loading-state">No schema data returned.</div>}

          {data && !loading && (view === 'discover' || view === 'map') && <>
            <div className="overview-stats">
              <div className="stat"><span>Source records</span><strong>{numberFormatter.format(recordCount('source'))}</strong><small>LegacyPark · MySQL</small></div>
              <div className="stat"><span>Destination records</span><strong>{numberFormatter.format(recordCount('target'))}</strong><small>ParkFlow · PostgreSQL</small></div>
              <div className="stat"><span>Tables discovered</span><strong>{data.source.table_count + data.target.table_count}</strong><small>Across both databases</small></div>
              <div className="stat"><span>Planning status</span><strong className="review-stat">Review required</strong><small>Nothing is approved or executed</small></div>
            </div>

            {view === 'discover' ? <>
              <div className="section-toolbar"><div><h2>Connected systems</h2><p>Live metadata and record counts from configured local databases.</p></div><label className="searchbox"><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Filter tables..." aria-label="Filter tables" /></label></div>
              <div className="databases-grid">
                <DatabasePanel title="LegacyPark" subtitle="SOURCE DATABASE" database={data.source} side="source" selected={selected?.side === 'source' ? selected.name : null} onSelect={(side, name) => setSelected({ side, name })} filter={search} />
                <DatabasePanel title="ParkFlow" subtitle="DESTINATION DATABASE" database={data.target} side="target" selected={selected?.side === 'target' ? selected.name : null} onSelect={(side, name) => setSelected({ side, name })} filter={search} />
              </div>
              {detailTable ? <TableDetails table={detailTable} side={selected!.side} /> : <div className="hint-panel"><CircleHelp size={18} /><span>Select a table to inspect its columns, types and relationships.</span></div>}
              <div className="next-action"><div><span className="micro-label">NEXT STEP</span><h3>Ready to explore the mapping?</h3><p>Compare source and destination field candidates generated by deterministic rules.</p></div><button type="button" className="primary-button" onClick={() => setView('map')}>Review mappings <ArrowRight size={16} /></button></div>
            </> : <>
              <div className="section-toolbar"><div><h2>Mapping studio</h2><p>Review traditional candidates, recorded experiments, or live AI planning.</p></div><span className="surface-pill"><Workflow size={14} /> Review-only workspace</span></div>
              <div className="mapping-mode-tabs" role="group" aria-label="Mapping planning method">
                <button type="button" className={mappingMode === 'traditional' ? 'active' : ''} aria-pressed={mappingMode === 'traditional'} onClick={() => setMappingMode('traditional')}><Workflow size={15} /> Traditional</button>
                <button type="button" className={mappingMode === 'ai' ? 'active' : ''} aria-pressed={mappingMode === 'ai'} onClick={() => setMappingMode('ai')}><Sparkles size={15} /> Recorded AI</button>
                <button type="button" className={mappingMode === 'compare' ? 'active' : ''} aria-pressed={mappingMode === 'compare'} onClick={() => setMappingMode('compare')}><ArrowLeftRight size={15} /> Compare</button>
                <button type="button" className={mappingMode === 'live' ? 'active' : ''} aria-pressed={mappingMode === 'live'} onClick={() => setMappingMode('live')}><Sparkles size={15} /> Live AI</button>
              </div>
              {mappingMode !== 'live' && <>
                {planning ? (
                  mappingMode === 'traditional' ? (
                    <MappingReview mappings={planning.mappings} selected={selectedMapping} onSelected={setSelectedMapping} />
                  ) : (
                    <RecordedComparison mode={mappingMode} mappings={planning.mappings} selected={selectedMapping} onSelected={setSelectedMapping} />
                  )
                ) : <div className="error-banner">Mapping suggestions unavailable.</div>}
                <div className="mapping-scope-note"><ShieldCheck size={15} /> All displayed AI evidence is recorded, synthetic, and unapproved. This interface does not call an AI provider or execute migrations.</div>
                <div className="clarification-entry">
                  <div><span className="micro-label">M3.3 · BUSINESS SEMANTICS</span><h3>Define migration business requirements</h3><p>Prepare your own eight business rules. Changes do not modify the recorded AI experiment.</p></div>
                  <button type="button" onClick={() => setClarificationOpen((open) => !open)} aria-expanded={clarificationOpen}>{clarificationOpen ? 'Hide editor' : 'Define business rules'} <ChevronDown size={15} /></button>
                </div>
                {clarificationOpen && <BusinessClarificationEditor />}
              </>}
            </>}
          </>}
          {view === 'validate' && <ValidationWorkspace schema={data?.source ?? null} />}
          {view === 'migrate' && <MigrateWorkspace goVerify={() => setView('verify')} />}
          {view === 'verify' && <VerifyWorkspace />}
          <div hidden={view !== 'map' || mappingMode !== 'live' || !data || loading}>
            <LivePlanningWorkspace active={view === 'map' && mappingMode === 'live' && !!data && !loading} />
          </div>
          <footer className="page-footer"><span>Demo data is synthetic. Database writes require explicit local backend enablement and one-time human confirmation.</span><span><ArrowDownRight size={13} /> Powered by the Migrato migration engine</span></footer>
        </div>
      </main>
    </div>
  )
}

export default App
