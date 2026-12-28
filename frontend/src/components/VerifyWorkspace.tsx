import { useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, Download, LoaderCircle, RefreshCcw, ShieldCheck } from 'lucide-react'
import { fetchCandidate } from '../lib/preflight'
import type { Candidate } from '../lib/preflight'
import { downloadEvidence, EXECUTION_TABLES, fetchDestination, MONEY_CATEGORIES, verifyDestination } from '../lib/execution'
import type { DestinationObservation, PersistedVerification } from '../lib/execution'
import './ExecutionWorkspace.css'

const number = (n: number) => n.toLocaleString('en-US')
const friendly: Record<string, string> = {
  assessed: 'Assessed fines', adjustments: 'Adjustments', payments: 'Payments', outstanding: 'Outstanding balance',
}
const errorText = (cause: unknown) => cause instanceof Error ? cause.message : 'Verification unavailable.'

export function VerifyWorkspace() {
  const [candidate, setCandidate] = useState<Candidate | null>(null)
  const [destination, setDestination] = useState<DestinationObservation | null>(null)
  const [report, setReport] = useState<PersistedVerification | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const pending = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([fetchCandidate(controller.signal), fetchDestination(controller.signal)])
      .then(([saved, observed]) => {
        if (!controller.signal.aborted) { setCandidate(saved); setDestination(observed); setError(null) }
      }).catch((cause: unknown) => { if (!controller.signal.aborted) setError(errorText(cause)) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [version])

  function refresh() {
    if (pending.current || busy || loading) return
    setCandidate(null); setDestination(null); setReport(null); setConfirmed(false); setError(null)
    setLoading(true); setVersion(value => value + 1)
  }
  async function verify() {
    if (pending.current || !candidate || !destination || !confirmed || busy || report) return
    pending.current = true; setBusy(true); setConfirmed(false); setError(null)
    try { setReport(await verifyDestination(candidate, destination, confirmed)) }
    catch (cause) { setError(errorText(cause)); setDestination(null); setCandidate(null) }
    finally { pending.current = false; setBusy(false) }
  }
  const verified = report?.verification_passed === true
  return <div className="ex-workspace">
    <section className="ex-card">
      <div className="ex-heading"><div><span className="micro-label">INDEPENDENT · READ-ONLY · PERSISTED DATA</span><h2>Verify your migration</h2><p>Re-read actual target records and compare each row and field against independently derived synthetic source rules.</p></div>
        <button className="outline-button" type="button" disabled={loading || busy} onClick={refresh}><RefreshCcw size={15}/> Refresh snapshot</button></div>
      {loading && <div className="ex-loading" role="status"><LoaderCircle size={18} className="spin"/> Reading destination identity and counts…</div>}
      {error && <div className="error-banner" role="alert"><AlertCircle size={17}/>{error}. No automatic retries were made.</div>}
      {destination && <>
        <div className="ex-metrics"><div><span>Observed destination</span><strong>{number(destination.destination_records)}</strong><small>Rows in {destination.destination.database}</small></div><div><span>Destination state</span><strong className="ex-medium">{destination.destination_empty ? 'Empty' : 'Populated'}</strong><small>Actual PostgreSQL observation</small></div><div><span>Execution mode</span><strong className="ex-medium">{destination.execution_enabled ? 'Enabled' : 'Disabled'}</strong><small>Backend controlled</small></div></div>
        <p className="ex-footnote">Database observation does not prove a historical commit or authorize future writes. Only read-only verification is available here.</p>
        <label className="ex-check"><input type="checkbox" checked={confirmed} disabled={!candidate || !!report || busy || loading} onChange={(e: { target: { checked: boolean } }) => setConfirmed(e.target.checked)}/><span>I authorize a read-only comparison of this exact observed destination with the current synthetic source. No migration will execute.</span></label>
        <button className="primary-button" type="button" disabled={!candidate || !confirmed || busy || !!report} onClick={verify}>{busy ? <LoaderCircle size={16} className="spin"/> : <ShieldCheck size={16}/>} {busy ? 'Verifying actual records…' : report ? 'Verification report received' : 'Run independent verification'}</button>
      </>}
    </section>
    {report && <>
      <section className={'ex-card ' + (verified ? 'ex-verified' : 'ex-danger')}>
        <div className="ex-heading"><div><span className="micro-label">PERSISTED DESTINATION · NEW READ SNAPSHOT</span><h3>{verified ? 'Destination verified' : 'Verification failed'}</h3><p>{verified ? 'The current observed destination matches independent source-derived expectations.' : 'The destination did not pass all checks. Do not claim successful migration or perform an automatic retry.'}</p></div>{verified ? <CheckCircle2 className="ex-ok" size={29}/> : <AlertCircle className="ex-bad" size={29}/>}</div>
        <div className="ex-metrics"><div><span>Matched records</span><strong>{number(report.record_verification.matched_records)}<small> / {number(report.record_verification.expected_records)}</small></strong><small>Independently matched</small></div>
          <div><span>Matched fields</span><strong>{number(report.record_verification.matched_fields)}<small> / {number(report.record_verification.expected_fields)}</small></strong><small>Field-level oracle</small></div>
          <div><span>Verification errors</span><strong>{number(report.record_verification.error_count)}</strong><small>Recorded mismatch count</small></div></div>
        <div className="ex-check-grid"><div>Candidate dry run <strong>{report.candidate_dry_run_passed ? 'Passed' : 'Failed'}</strong></div><div>Constraints & relationships <strong>{report.constraint_validation_passed ? 'Passed' : 'Failed'}</strong></div><div>Record reconciliation <strong>{report.record_verification.passed ? 'Passed' : 'Failed'}</strong></div><div>Financial reconciliation <strong>{report.financial_reconciliation.passed ? 'Passed' : 'Failed'}</strong></div></div>
        <p className="ex-footnote">0 writes during verification · 0 AI requests · Historical commit provenance not established by this snapshot</p>
      </section>
      <section className="ex-card"><h3>Record-level reconciliation</h3><p className="ex-muted">Expected, observed, and matched records from five actual PostgreSQL tables.</p>
        <div className="ex-table-scroll"><table className="ex-table ex-wide"><thead><tr><th>Target table</th><th>Expected</th><th>Observed</th><th>Matched</th><th>Missing</th><th>Unexpected</th></tr></thead><tbody>{EXECUTION_TABLES.map(name => { const t = report.record_verification.table_results[name];return <tr key={name}><td><code>{name}</code></td><td>{number(t.expected_records)}</td><td>{number(t.actual_records)}</td><td className={t.matched_records === t.expected_records ? 'ex-ok' : 'ex-bad'}>{number(t.matched_records)}</td><td>{number(t.missing_records)}</td><td>{number(t.unexpected_records)}</td></tr> })}</tbody></table></div>
        {report.record_verification.error_count > 0 && <details className="ex-details"><summary>Mismatch categories</summary><ul>{Object.entries(report.record_verification.errors).map(([name, n]) => <li key={name}>{name}: {number(typeof n === 'number' ? n : 0)}</li>)}</ul></details>}
      </section>
      <section className="ex-card"><h3>Financial integrity</h3><p className="ex-muted">All amounts are stored and compared as exact integer cents, not floating-point approximations.</p><div className="ex-table-scroll"><table className="ex-table ex-wide"><thead><tr><th>Category</th><th>Source expectation (¢)</th><th>Persisted destination (¢)</th><th>Difference (¢)</th></tr></thead><tbody>{MONEY_CATEGORIES.map(name => <tr key={name}><td>{friendly[name]}</td><td>{number(report.financial_reconciliation.expected_totals_cents[name])}</td><td>{number(report.financial_reconciliation.candidate_totals_cents[name])}</td><td className={report.financial_reconciliation.differences_cents[name] === 0 ? 'ex-ok' : 'ex-bad'}>{number(report.financial_reconciliation.differences_cents[name])}</td></tr>)}</tbody></table></div><div className="ex-inline"><span>Invalid citations</span><strong>{number(report.financial_reconciliation.invalid_citations)}</strong></div><div className="ex-inline"><span>Invalid payments</span><strong>{number(report.financial_reconciliation.invalid_payments)}</strong></div><div className="ex-inline"><span>Status distribution</span><strong>{report.financial_reconciliation.status_counts_match ? 'Matched' : 'Mismatch'}</strong></div></section>
      <section className="ex-card"><h3>Verification evidence</h3><p className="ex-muted">Fingerprint values bind this report to the observed snapshots, but do not prevent later external changes.</p><details className="ex-details" open><summary>Hashes and timestamps</summary><div className="ex-digests"><span>Report SHA-256</span><code>{report.verification_sha256}</code><span>Source snapshot</span><code>{report.source_snapshot_sha256}</code><span>Destination snapshot</span><code>{report.destination_snapshot_sha256}</code><span>Reviewed plan</span><code>{report.plan_sha256}</code><span>Verified at</span><code>{report.verified_at_utc}</code></div></details><button type="button" className="primary-button" onClick={() => downloadEvidence(report, 'migrato-destination-verification-' + report.verification_sha256.slice(0,12) + '.json')}><Download size={16}/> Download verification evidence JSON</button></section>
    </>}
    <div className="mapping-scope-note"><ShieldCheck size={15}/> Verification does not execute migrations, modify the destination, or prove historical write provenance.</div>
  </div>
}
