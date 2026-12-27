import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, LoaderCircle, RefreshCcw, ShieldCheck, Sparkles } from 'lucide-react'
import { BusinessClarificationEditor } from './BusinessClarificationEditor'
import type { PreparedClarification } from '../lib/clarifications'
import type { StructuredSuggestion } from '../lib/recorded'
import { compareMappings, fetchLiveStatus, generateLiveProposal, liveBlockedReason, reviseLiveProposal } from '../lib/live'
import type { LiveReport, LiveStatus } from '../lib/live'
import './LivePlanningWorkspace.css'

const format = new Intl.NumberFormat('en-US')
const fieldList = (items: { table: string; column: string }[]) => items.map((i) => `${i.table}.${i.column}`).join(', ')

function Suggestion({ item }: { item: StructuredSuggestion }) {
  return <details className="live-suggestion">
    <summary>
      <span><strong>{item.operation}</strong><small>{item.source_table ?? 'No source selected'}</small></span>
      <span className={item.needs_review || item.operation === 'unknown' ? 'live-flag warning' : 'live-flag'}>
        {item.needs_review || item.operation === 'unknown' ? 'Review flagged' : 'No review flag'}
      </span>
    </summary>
    <p>{item.explanation}</p>
    <dl>
      <dt>Inputs</dt><dd>{item.inputs.length ? item.inputs.map((input, i) =>
        <div key={i}>{input.kind === 'column' ? (input.column ?? 'Unspecified column') :
          `Sum ${input.table ?? '?' }.${input.value_column ?? '?'} where ${input.foreign_key ?? '?'} = ${input.local_key ?? '?'}`}</div>) : 'None'}</dd>
      {item.part && <><dt>Name part</dt><dd>{item.part}</dd></>}
      {item.namespace && <><dt>UUID namespace</dt><dd>{item.namespace}</dd></>}
      {item.enum_entries !== null && <><dt>Enum mapping</dt><dd>{item.enum_entries.map((e, i) => <div key={i}>{e.source_value} → {e.target_value}</div>)}</dd></>}
      <dt>Model confidence</dt><dd>{Math.round(item.confidence * 100)}% (not measured accuracy)</dd>
    </dl>
  </details>
}

function ReportSummary({ report }: { report: LiveReport }) {
  const coverage = report.mapping_coverage
  const flagged = report.suggestions.filter((s) => s.needs_review).length
  return <section className="live-report">
    <div className="live-report-heading">
      <div><h3>{report.mode === 'live_ai' ? 'Initial live proposal' : 'Revised live proposal'}</h3><p>{report.model}</p></div>
      <span className="live-flag warning">Review required</span>
    </div>
    <div className="live-metrics">
      <div><strong>{coverage.covered_count}/{coverage.expected_count}</strong><small>Fields covered</small></div>
      <div><strong>{flagged}</strong><small>Suggestions flagged</small></div>
      <div><strong>{coverage.unresolved_fields.length}</strong><small>Unresolved fields</small></div>
      <div><strong>{report.questions.length}</strong><small>Open questions</small></div>
    </div>
    <div className="live-report-meta">
      <span>{report.elapsed_seconds.toFixed(1)}s provider elapsed</span>
      <span>{report.usage ? `${format.format(report.usage.total_tokens)} tokens` : 'Token usage unavailable'}</span>
      <span>1 reported AI request · 0 destination writes</span>
    </div>
    <details className="live-report-details">
      <summary>Coverage, questions, assumptions and provenance</summary>
      <dl>
        <dt>Missing fields</dt><dd>{fieldList(coverage.missing) || 'None reported'}</dd>
        <dt>Duplicate fields</dt><dd>{fieldList(coverage.duplicates) || 'None reported'}</dd>
        <dt>Unexpected fields</dt><dd>{fieldList(coverage.unexpected) || 'None reported'}</dd>
        <dt>Explicit abstentions</dt><dd>{fieldList(coverage.explicit_abstentions) || 'None reported'}</dd>
        <dt>Unresolved fields</dt><dd>{fieldList(coverage.unresolved_fields) || 'None reported'}</dd>
        <dt>Identifier checks</dt><dd>{report.validation_errors === undefined ? 'Not reported for revision' : report.validation_errors.length ? report.validation_errors.join('; ') : 'No identifier errors reported'}</dd>
        <dt>Input / output tokens</dt><dd>{report.usage ? `${format.format(report.usage.input_tokens)} / ${format.format(report.usage.output_tokens)}` : 'Unavailable'}</dd>
        <dt>Evidence SHA-256</dt><dd><code>{report.evidence_sha256}</code></dd>
        {report.clarification_sha256 && <><dt>Clarifications SHA-256</dt><dd><code>{report.clarification_sha256}</code></dd></>}
        {report.revision_input_sha256 && <><dt>Revision input SHA-256</dt><dd><code>{report.revision_input_sha256}</code></dd></>}
      </dl>
      <h4>Questions</h4>{report.questions.length ? <ul>{report.questions.map((q, i) => <li key={i}>{q}</li>)}</ul> : <p>None reported.</p>}
      <h4>Assumptions</h4>{report.assumptions.length ? <ul>{report.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul> : <p>None reported.</p>}
    </details>
  </section>
}

function MappingTable({ initial, revised }: { initial: LiveReport; revised: LiveReport | null }) {
  const [table, setTable] = useState('all')
  const [onlyChanged, setOnlyChanged] = useState(false)
  const rows = compareMappings(initial, revised ?? initial)
  const tables = [...new Set(rows.map((row) => row.table))]
  const changed = rows.filter((row) => row.changed).length
  const reviewChanged = rows.filter((row) => row.reviewChanged).length
  const visible = rows.filter((row) => (table === 'all' || row.table === table) &&
    (!revised || !onlyChanged || row.changed || row.reviewChanged))
  return <section className="live-panel">
    <div className="live-heading"><div><h3>{revised ? 'Before and after' : 'Proposed field mappings'}</h3>
      <p>{revised ? `${changed} fields with changed mapping parameters · ${reviewChanged} with changed review flags. Not an accuracy score.` : 'Expand each suggestion to inspect transformation parameters and reasoning.'}</p></div></div>
    <div className="live-filters">
      <label>Target table <select value={table} onChange={(event) => setTable(event.target.value)}>
        <option value="all">All tables</option>{tables.map((name) => <option key={name} value={name}>{name}</option>)}
      </select></label>
      {revised && <label className="live-check"><input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} /> Changed fields only</label>}
    </div>
    <div className="live-table-scroll"><table className="live-mapping-table">
      <thead><tr><th>Destination field</th><th>Initial suggestion</th>{revised && <><th>Revised suggestion</th><th>Difference</th></>}</tr></thead>
      <tbody>{visible.map((row) => <tr key={JSON.stringify([row.table, row.column])}>
        <th scope="row"><small>{row.table}</small>{row.column}</th>
        <td>{row.initial.length ? row.initial.map((s, i) => <Suggestion key={i} item={s} />) : 'Missing'}</td>
        {revised && <><td>{row.revised.length ? row.revised.map((s, i) => <Suggestion key={i} item={s} />) : 'Missing'}</td>
          <td><span className={row.changed || row.reviewChanged ? 'live-flag changed' : 'live-flag'}>{row.changed ? 'Mapping changed' : row.reviewChanged ? 'Review changed' : 'Unchanged'}</span></td></>}
      </tr>)}</tbody>
    </table></div>
    {!visible.length && <p>No matching suggestions.</p>}
    <p className="live-small">Coverage and review flags are not proof of semantic correctness. Every live proposal remains unapproved.</p>
  </section>
}

export function LivePlanningWorkspace({ active }: { active: boolean }) {
  const [status, setStatus] = useState<LiveStatus | null>(null)
  const [checking, setChecking] = useState(false)
  const [statusError, setStatusError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busy, setBusy] = useState<'generate' | 'revise' | null>(null)
  const [halted, setHalted] = useState(false)
  const [generateConsent, setGenerateConsent] = useState(false)
  const [revisionConsent, setRevisionConsent] = useState(false)
  const [initial, setInitial] = useState<LiveReport | null>(null)
  const [revised, setRevised] = useState<LiveReport | null>(null)
  const [prepared, setPrepared] = useState<PreparedClarification | null>(null)
  const busyRef = useRef(false)
  const statusSequence = useRef(0)

  const refreshStatus = useCallback(async () => {
    const ticket = ++statusSequence.current
    setChecking(true)
    setStatus(null)
    setStatusError(null)
    setGenerateConsent(false)
    setRevisionConsent(false)
    try {
      const result = await fetchLiveStatus()
      if (ticket === statusSequence.current) setStatus(result)
    } catch {
      if (ticket === statusSequence.current) setStatusError('Unable to verify live planning status. No paid requests are enabled.')
    } finally {
      if (ticket === statusSequence.current) setChecking(false)
    }
  }, [])

  useEffect(() => {
    if (active && !busyRef.current) void refreshStatus()
  }, [active, refreshStatus])

  const onPreparedChange = useCallback((doc: PreparedClarification | null) => {
    setPrepared(doc)
    setRevisionConsent(false)
  }, [])

  const generateBlock = liveBlockedReason(status, 'generate')
  const revisionBlock = liveBlockedReason(status, 'revise')
  const mismatchedRules = revised !== null && revised.clarification_sha256 !== prepared?.approval_sha256

  async function submit(stage: 'generate' | 'revise') {
    if (!active || busyRef.current || checking || halted) return
    if (stage === 'generate' && (initial || generateBlock || !generateConsent)) return
    if (stage === 'revise' && (!initial || !prepared || revised || revisionBlock || !revisionConsent)) return
    busyRef.current = true
    setBusy(stage)
    setActionError(null)
    setGenerateConsent(false)
    setRevisionConsent(false)
    try {
      if (stage === 'generate') {
        const result = await generateLiveProposal(generateConsent)
        setInitial(result)
      } else if (initial && prepared) {
        const result = await reviseLiveProposal(initial, prepared, revisionConsent)
        setRevised(result)
      }
    } catch (cause: unknown) {
      setHalted(true)
      setActionError(cause instanceof Error ? cause.message : 'The request outcome could not be verified.')
    } finally {
      await refreshStatus()
      busyRef.current = false
      setBusy(null)
    }
  }

  return <div className="live-workspace">
    <section className="live-panel">
      <div className="live-heading">
        <div><span className="micro-label">SYNTHETIC PARKING DEMO</span><h2>Live AI planning</h2><p>Generate an initial proposal, clarify business rules, and request one revision.</p></div>
        <span className="live-flag"><ShieldCheck size={14} /> Review only</span>
      </div>
      <div className="live-warning"><AlertCircle size={19} /><div><strong>Optional paid experiment</strong><p>Use only the fictional parking dataset and synthetic business requirements. Generation sends schema metadata and aggregate financial evidence to the configured AI provider; revision also sends the original proposal and confirmed rules. Do not enter private data. Nothing here executes a migration.</p></div></div>
      <div className="live-heading live-status-heading">
        <h3>Server status</h3>
        <button type="button" className="live-secondary" disabled={checking || busy !== null} onClick={() => { void refreshStatus() }}><RefreshCcw size={15} className={checking ? 'spin' : ''} /> Refresh status</button>
      </div>
      {checking && <p role="status">Checking availability and request budget…</p>}
      {statusError && <p className="live-error" role="alert">{statusError}</p>}
      {status && <>
        <div className="live-metrics">
          <div><strong className={status.enabled ? 'live-positive' : ''}>{status.enabled ? 'Enabled' : 'Disabled'}</strong><small>Live AI</small></div>
          <div><strong>{status.provider_configured ? 'Configured' : 'Missing'}</strong><small>Provider</small></div>
          <div><strong>{status.requests_remaining} / {status.request_limit}</strong><small>Requests remaining</small></div>
          <div><strong>{format.format(status.max_output_tokens_per_request)}</strong><small>Max output tokens / call</small></div>
        </div>
        <p className="live-small">{status.model} · {status.requests_used} attempt(s) reserved/used in this server process. Budget and retained proposal IDs reset if the server restarts; this is not a dollar limit. Browser reload loses the current UI session.</p>
      </>}
      {actionError && <div className="live-error" role="alert"><strong>{actionError}</strong><p>Further paid actions are locked in this page session. Check the server budget and logs before starting a new experiment. No automatic retry was made.</p></div>}
    </section>

    <section className="live-panel">
      <div className="live-heading"><div><h3>1. Generate initial proposal</h3><p>One provider request. No business rules supplied yet.</p></div>{initial && <span className="live-positive"><CheckCircle2 size={16} /> Received</span>}</div>
      {!initial && <>
        {generateBlock && !checking && <p className="live-small">{generateBlock}</p>}
        <label className="live-check"><input type="checkbox" checked={generateConsent} disabled={!!generateBlock || checking || busy !== null || halted} onChange={(e) => setGenerateConsent(e.target.checked)} />
          I verified the data is synthetic and authorize one potentially billable AI request for the initial proposal.</label>
        <button type="button" className="live-primary" disabled={!!generateBlock || !generateConsent || checking || busy !== null || halted} onClick={() => { void submit('generate') }}>
          {busy === 'generate' ? <LoaderCircle size={17} className="spin" /> : <Sparkles size={17} />}{busy === 'generate' ? 'Generating…' : 'Generate live proposal'}
        </button>
      </>}
      {busy === 'generate' && <p className="live-small" role="status">Waiting for the provider. You may change workspace tabs, but do not reload or close the page.</p>}
    </section>

    {initial && <>
      <ReportSummary report={initial} />
      {!revised && <MappingTable initial={initial} revised={null} />}
      <section className="live-panel">
        <div className="live-heading"><div><h3>2. Confirm business requirements</h3><p>Review the draft above, then prepare all eight rules. Preparation is local; it does not contact the AI provider.</p></div></div>
        <BusinessClarificationEditor onPreparedChange={onPreparedChange} locked={busy === 'revise'} />
      </section>
      <section className="live-panel">
        <div className="live-heading"><div><h3>3. Request a clarification-assisted revision</h3><p>Uses the server-retained initial proposal, the same evidence, and the prepared document.</p></div>{revised && <span className="live-positive"><CheckCircle2 size={16} /> Received</span>}</div>
        {prepared ? <p className="live-small">Prepared clarification digest: <code>{prepared.approval_sha256}</code></p> : <p className="live-small">Confirm and prepare the requirements first.</p>}
        {!revised && <>
          {revisionBlock && !checking && <p className="live-small">{revisionBlock}</p>}
          <label className="live-check"><input type="checkbox" checked={revisionConsent} disabled={!prepared || !!revisionBlock || checking || busy !== null || halted} onChange={(e) => setRevisionConsent(e.target.checked)} />
            I authorize one potentially billable revision request using these exact synthetic requirements. This does not authorize migration execution.</label>
          <button type="button" className="live-primary" disabled={!prepared || !!revisionBlock || !revisionConsent || checking || busy !== null || halted} onClick={() => { void submit('revise') }}>
            {busy === 'revise' ? <LoaderCircle size={17} className="spin" /> : <Sparkles size={17} />}{busy === 'revise' ? 'Revising…' : 'Revise live proposal'}
          </button>
        </>}
        {busy === 'revise' && <p className="live-small" role="status">Waiting for the provider. Requirements are locked during this request. Do not reload the page.</p>}
        {mismatchedRules && <div className="live-warning"><AlertCircle size={16} /><p>The revision below used a previously confirmed document. It does not reflect your current rules. This experiment does not allow a second revision.</p></div>}
      </section>
      {revised && <><ReportSummary report={revised} /><MappingTable initial={initial} revised={revised} /></>}
    </>}
    <div className="mapping-scope-note"><ShieldCheck size={15} /> Live proposals are review-only. No executable plan, migration approval, database writes, or benchmark accuracy claims.</div>
  </div>
}
