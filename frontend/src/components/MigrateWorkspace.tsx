import { useEffect, useRef, useState } from 'react'
import { AlertCircle, ArrowRight, CheckCircle2, Database, Download, LoaderCircle, LockKeyhole, RefreshCcw, ShieldCheck } from 'lucide-react'
import { fetchCandidate } from '../lib/preflight'
import type { Candidate } from '../lib/preflight'
import {
  approveExecution, downloadEvidence, executeApproved, EXECUTION_TABLES,
  fetchDestination, fetchExecutionStatus, freshExecutionPreflight,
} from '../lib/execution'
import type {
  DestinationObservation, ExecutionApproval, ExecutionCommit, ExecutionPreflight, ExecutionStatus,
} from '../lib/execution'
import './ExecutionWorkspace.css'

const number = (n: number) => n.toLocaleString('en-US')
const message = (error: unknown) => error instanceof Error ? error.message : 'Local operation failed. No automatic retry was made.'

export function MigrateWorkspace({ goVerify }: { goVerify: () => void }) {
  const [candidate, setCandidate] = useState<Candidate | null>(null)
  const [destination, setDestination] = useState<DestinationObservation | null>(null)
  const [status, setStatus] = useState<ExecutionStatus | null>(null)
  const [preflight, setPreflight] = useState<ExecutionPreflight | null>(null)
  const [approval, setApproval] = useState<ExecutionApproval | null>(null)
  const [committed, setCommitted] = useState<ExecutionCommit | null>(null)
  const [preflightChecked, setPreflightChecked] = useState(false)
  const [approvalChecked, setApprovalChecked] = useState(false)
  const [approvalPhrase, setApprovalPhrase] = useState('')
  const [executionChecked, setExecutionChecked] = useState(false)
  const [executionPhrase, setExecutionPhrase] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const pending = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      fetchCandidate(controller.signal),
      fetchDestination(controller.signal),
      fetchExecutionStatus(controller.signal),
    ]).then(([saved, observed, execution]) => {
      if (controller.signal.aborted) return
      setCandidate(saved); setDestination(observed); setStatus(execution); setError(null)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) setError(message(cause))
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [refresh])

  function reset() {
    if (pending.current) return
    setCandidate(null); setDestination(null); setStatus(null); setPreflight(null)
    setApproval(null); setCommitted(null); setPreflightChecked(false)
    setApprovalChecked(false); setApprovalPhrase(''); setExecutionChecked(false)
    setExecutionPhrase(''); setError(null); setLoading(true); setRefresh(n => n + 1)
  }
  async function runPreflight() {
    if (pending.current || !candidate || !destination || !preflightChecked) return
    pending.current = true; setBusy('preflight'); setError(null)
    setPreflightChecked(false); setApproval(null); setCommitted(null)
    setApprovalChecked(false); setApprovalPhrase(''); setExecutionChecked(false); setExecutionPhrase('')
    try {
      const report = await freshExecutionPreflight(candidate, preflightChecked)
      setPreflight(report)
      const observed = await fetchDestination()
      setDestination(observed)
      setStatus(await fetchExecutionStatus())
      if (report.destination_sha256 !== observed.destination_sha256 ||
          EXECUTION_TABLES.some(name => report.destination_table_counts[name] !== observed.destination_table_counts[name])) {
        setPreflight(null)
        throw new Error('Destination changed after preflight. Refresh and run preflight again.')
      }
    } catch (cause) {
      setPreflight(null); setError(message(cause))
    } finally { pending.current = false; setBusy(null) }
  }
  async function approve() {
    if (pending.current || !candidate || !preflight || !destination ||
        !preflight.approval_eligible || !destination.destination_empty ||
        !destination.execution_enabled || !approvalChecked || approvalPhrase !== 'migrato_execution') return
    pending.current = true; setBusy('approve'); setError(null)
    setApprovalChecked(false); setApprovalPhrase('')
    try { setApproval(await approveExecution(candidate, preflight, destination, approvalChecked, approvalPhrase)); setStatus(await fetchExecutionStatus()) }
    catch (cause) { setApproval(null); setPreflight(null); setError(message(cause)) }
    finally { pending.current = false; setBusy(null) }
  }
  async function execute() {
    if (pending.current || !candidate || !preflight || !approval || !destination ||
        !destination.execution_enabled || !destination.destination_empty ||
        !preflight.approval_eligible || !executionChecked ||
        executionPhrase !== 'EXECUTE INTO migrato_execution') return
    pending.current = true; setBusy('execute'); setError(null)
    setApproval(null); setExecutionChecked(false); setExecutionPhrase('')
    try {
      // No automatic retries: the outcome of a network failure can be ambiguous.
      const result = await executeApproved(candidate, preflight, approval, destination, executionChecked, executionPhrase)
      setCommitted(result)
      setDestination(await fetchDestination())
      setStatus(await fetchExecutionStatus())
      setPreflight(null)
    } catch (cause) {
      setPreflight(null); setCommitted(null); setDestination(null); setStatus(null)
      setError(message(cause) + ' Inspect the actual destination in Verify. Do not automatically retry this transaction.')
    } finally { pending.current = false; setBusy(null) }
  }

  const populated = !!destination && !destination.destination_empty
  const canApprove = !!preflight?.approval_eligible && !!destination?.destination_empty && !!destination?.execution_enabled && !!status?.pending_preflight
  const canExecute = !!approval && !!destination?.destination_empty && !!destination?.execution_enabled && !!status?.active_approval && !!status?.execution_available
  const currentPhase = populated ? 'Destination populated' : destination?.execution_enabled ? 'Execution operator-enabled' : 'Execution disabled'

  return <div className="ex-workspace">
    <section className="ex-card ex-overview">
      <div className="ex-heading"><div><span className="micro-label">MIGRATION TARGET · ISOLATED DATABASE</span><h2>Migration execution</h2><p>Inspect an actual PostgreSQL destination, run a fresh preflight and require explicit approval for any write.</p></div>
        <button type="button" className="outline-button" onClick={reset} disabled={loading || busy !== null}><RefreshCcw size={15}/> Refresh state</button></div>
      {loading && <div className="ex-loading" role="status"><LoaderCircle size={18} className="spin"/> Inspecting isolated destination…</div>}
      {error && <div className="error-banner" role="alert"><AlertCircle size={16}/>{error}</div>}
      {destination && <>
        <div className="ex-metrics"><div><span>Destination records</span><strong>{number(destination.destination_records)}</strong><small>Actual database count</small></div>
          <div><span>Destination status</span><strong className="ex-medium">{destination.destination_empty ? 'Empty' : 'Populated'}</strong><small>{destination.destination.database} · PostgreSQL</small></div>
          <div><span>Operator mode</span><strong className="ex-medium">{destination.execution_enabled ? 'Enabled' : 'Disabled'}</strong><small>Determined by backend configuration</small></div></div>
        <div className={populated ? 'ex-notice ex-good' : 'ex-notice'}><Database size={19}/><div><strong>{currentPhase}</strong><p>{populated
          ? 'The isolated destination already contains records. New migration approval and execution are blocked; preserve this dataset and independently verify its contents.'
          : destination.execution_enabled
            ? 'An empty destination was observed. Only a fresh successful preflight, short-lived human approval, and a second typed confirmation can permit execution.'
            : 'Execution is disabled by the local backend. Preflight remains read-only; no frontend control can override the server kill switch.'}</p></div></div>
        <table className="ex-table"><thead><tr><th>Destination table</th><th>Observed rows</th></tr></thead><tbody>{EXECUTION_TABLES.map(name => <tr key={name}><td><code>{name}</code></td><td>{number(destination.destination_table_counts[name])}</td></tr>)}</tbody></table>
        <details className="ex-details"><summary>Destination identity and provenance</summary><p>Database: {destination.destination.database} · Host: {destination.destination.host}:{destination.destination.port}</p><code>Identity SHA-256: {destination.destination_sha256}</code><p>Observed: {destination.observed_at_utc}</p><p>Historical commit proven: No. An observed database is not itself evidence of which process wrote the rows.</p></details>
      </>}
    </section>

    <section className="ex-card">
      <div className="ex-heading"><div><span className="micro-label">STEP 01 · FRESH EVIDENCE</span><h3>Preflight the saved reviewed plan</h3><p>Recompile against current schemas, check the source snapshot, evaluate transformations and independently reconcile the candidate in memory.</p></div><ShieldCheck size={22}/></div>
      {candidate && <div className="ex-inline"><span>Archived candidate</span><strong>{candidate.candidate_tables} tables · {candidate.candidate_fields} fields · Not approved</strong></div>}
      <label className="ex-check"><input type="checkbox" checked={preflightChecked} onChange={(e: { target: { checked: boolean } }) => setPreflightChecked(e.target.checked)} disabled={!candidate || loading || !!busy || !!preflight}/><span>Run a fresh read-only preflight of the preserved synthetic candidate. This is not execution approval.</span></label>
      <button type="button" className="outline-button" onClick={runPreflight} disabled={!candidate || !destination || !preflightChecked || !!busy || !!preflight}><span>{busy === 'preflight' ? 'Checking snapshot…' : preflight ? 'Preflight received' : 'Run fresh preflight'}</span>{busy === 'preflight' ? <LoaderCircle size={16} className="spin"/> : <ArrowRight size={16}/>}</button>
      {preflight && <><div className="ex-inline"><span>Dry run</span><strong className={preflight.dry_run_passed ? 'ex-ok' : 'ex-bad'}>{preflight.dry_run_passed ? 'Passed' : 'Failed'}</strong></div><div className="ex-inline"><span>Approval eligibility</span><strong>{preflight.approval_eligible ? 'Eligible' : 'Blocked'}</strong></div>
        <div className="ex-inline"><span>Source rows</span><strong>{number(preflight.source_records)}</strong></div>
        {preflight.execution_blockers.length > 0 && <div className="ex-notice"><LockKeyhole size={17}/><div><strong>Current execution blockers</strong><ul>{preflight.execution_blockers.map((item, i) => <li key={i}>{item}</li>)}</ul></div></div>}
        <button type="button" className="outline-button" onClick={() => downloadEvidence(preflight, 'migrato-execution-preflight.json')}><Download size={16}/> Export preflight evidence</button>
      </>}
      <p className="ex-footnote">Preflight creates no database records or AI requests. It does not authorize execution.</p>
    </section>

    <section className="ex-card">
      <div className="ex-heading"><div><span className="micro-label">STEP 02 · SHORT-LIVED LOCAL APPROVAL</span><h3>Confirm the exact destination</h3><p>Approval is available only after a fresh passing preflight on an empty database, with the execution kill switch explicitly enabled.</p></div><LockKeyhole size={21}/></div>
      <label className="ex-check"><input type="checkbox" checked={approvalChecked} onChange={(e: { target: { checked: boolean } }) => setApprovalChecked(e.target.checked)} disabled={!canApprove || !!busy || !!approval}/><span>I have reviewed the plan and fresh preflight and approve a one-time migration into this isolated destination.</span></label>
      <label className="ex-label">Type destination database name<input aria-label="Type destination database name" value={approvalPhrase} onChange={(e: { target: { value: string } }) => setApprovalPhrase(e.target.value)} placeholder="migrato_execution" autoComplete="off" spellCheck={false} disabled={!canApprove || !!busy || !!approval}/></label>
      <button type="button" className="outline-button" onClick={approve} disabled={!canApprove || !approvalChecked || approvalPhrase !== 'migrato_execution' || !!busy || !!approval}>{busy === 'approve' ? <LoaderCircle size={16} className="spin"/> : <ShieldCheck size={16}/>} {approval ? 'Human approval recorded' : 'Request one-time approval'}</button>
      {approval && <div className="ex-notice ex-good"><CheckCircle2 size={18}/><div><strong>Server-issued approval</strong><p>Valid until {approval.expires_at_utc}. This approval is kept in server process memory and may expire or be invalidated by a restart. It is not yet an execution.</p></div></div>}
    </section>

    <section className="ex-card ex-danger">
      <div className="ex-heading"><div><span className="micro-label">STEP 03 · ONE-SHOT TRANSACTION</span><h3>Execute the approved migration</h3><p>No retry, automatic resubmission, reset or overwrite. The backend rechecks the approval, source and destination before attempting a transaction.</p></div><AlertCircle size={22}/></div>
      <label className="ex-check"><input type="checkbox" checked={executionChecked} onChange={(e: { target: { checked: boolean } }) => setExecutionChecked(e.target.checked)} disabled={!canExecute || !!busy}/><span>I understand that this action writes rows to the isolated database and the approval will be consumed even if execution fails.</span></label>
      <label className="ex-label">Type the full execution phrase<input aria-label="Type full execution phrase" value={executionPhrase} onChange={(e: { target: { value: string } }) => setExecutionPhrase(e.target.value)} placeholder="EXECUTE INTO migrato_execution" spellCheck={false} autoComplete="off" disabled={!canExecute || !!busy}/></label>
      <button className="ex-danger-button" type="button" onClick={execute} disabled={!canExecute || !executionChecked || executionPhrase !== 'EXECUTE INTO migrato_execution' || !!busy}>
        {busy === 'execute' ? <LoaderCircle size={16} className="spin"/> : <Database size={16}/>} {busy === 'execute' ? 'Executing one time…' : 'Execute one-shot migration'}
      </button>
      {committed && <div className="ex-notice ex-good"><CheckCircle2 size={19}/><div><strong>API reported a committed migration of {number(committed.inserted_records)} rows.</strong><p>The response is not a substitute for an independent persisted verification. Continue to Verify.</p><button className="outline-button" type="button" onClick={() => downloadEvidence(committed, 'migrato-committed-api-result.json')}><Download size={15}/> Export commit response</button></div></div>}
      <button type="button" className="outline-button" onClick={goVerify} disabled={busy !== null}><ShieldCheck size={16}/> Open independent verification <ArrowRight size={16}/></button>
      <p className="ex-footnote">All control decisions must also be enforced by the backend. The existing 10,000-row destination is intentionally preserved.</p>
    </section>
    {status && <p className="ex-footnote">Server process memory: {status.execution_completed ? `${number(status.committed_records)} committed rows reported in this process` : 'no retained commit record'}. This is separate from live database observation.</p>}
  </div>
}
