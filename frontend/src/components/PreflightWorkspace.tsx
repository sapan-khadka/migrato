import { useEffect,useRef,useState } from 'react'
import { AlertCircle,CheckCircle2,Download,LoaderCircle,LockKeyhole,RefreshCcw,ShieldCheck } from 'lucide-react'
import { fetchCandidate,runPreflight,TABLES,FINANCIAL_KEYS } from '../lib/preflight'
import type { Candidate,PreflightReport,PreflightResult } from '../lib/preflight'
import './PreflightWorkspace.css'

const number=(v:number|null|undefined)=>v==null?'—':v.toLocaleString('en-US')
const errorText=(e:unknown)=>e instanceof Error?e.message:'Dry-run workspace unavailable.'
const labels={assessed:'Assessed fines',adjustments:'Adjustments',payments:'Payments',outstanding:'Outstanding balance'}

function Check({passed}:{passed:boolean|null|undefined}){
  return <span className={'pf-status '+(passed===true?'pf-pass':passed===false?'pf-fail':'pf-skipped')}>
    {passed===true?<CheckCircle2 size={14}/>:passed===false?<AlertCircle size={14}/>:null}
    {passed===true?'Passed':passed===false?'Failed':'Not completed'}
  </span>
}
function Provenance({candidate,report}:{candidate:Candidate;report?:PreflightReport}){
  const entries=[['Archive',candidate.artifact_sha256],['Review',candidate.review_sha256],['Plan',candidate.plan_sha256],
    ['Proposal',candidate.proposal_sha256],['Evidence',candidate.evidence_sha256],
    ...(report?[['Source snapshot',report.source_snapshot_sha256],['Preflight',report.preflight_sha256]]:[])]
  return <details className="vr-detail"><summary>{report?'Snapshot and report provenance':'Archived candidate provenance'}</summary>
    <dl>{entries.map(([label,digest])=><div className="pf-diagnostic" key={label}><dt>{label} SHA-256</dt><dd><code>{digest}</code></dd></div>)}</dl>
    {report&&<p className="vr-muted">Server-reported digests describe the checked snapshot; they do not lock future database changes.</p>}
  </details>
}
function download(result:PreflightResult){
  // Preserve the original server JSON rather than formatting numeric values again.
  const url=URL.createObjectURL(new Blob([result.rawJson],{type:'application/json'}))
  const a=document.createElement('a');a.href=url
  a.download='migrato-local-live-preflight-'+result.report.preflight_sha256.slice(0,12)+'.json'
  document.body.appendChild(a);a.click();a.remove()
  window.setTimeout(()=>URL.revokeObjectURL(url),1000)
}
function Report({result}:{result:PreflightResult}){
  const r=result.report,v=r.record_verification,f=r.financial_reconciliation
  return <>
    <section className={'vr-card pf-result '+(r.dry_run_passed?'pf-result-pass':'pf-result-fail')} aria-label="Dry-run result">
      <div className="vr-head"><div><h3>{r.dry_run_passed?<CheckCircle2 size={20}/>:<AlertCircle size={20}/>} {r.dry_run_passed?'Dry run passed':'Dry run failed'}</h3>
        <p>In-memory candidate · {r.elapsed_seconds.toLocaleString('en-US',{maximumFractionDigits:4})} s evaluation time</p></div>
        <span className="warning-pill">Execution locked</span></div>
      <div className="vr-metrics pf-metrics">
        <div><strong>{number(r.source_records)}</strong><small>Source records</small></div>
        <div><strong>{number(r.transformed_records)}</strong><small>Transformed records</small></div>
        <div><strong>{number(v?.matched_records)}<span> / {number(v?.expected_records)}</span></strong><small>Independently matched records</small></div>
        <div><strong>{number(v?.matched_fields)}<span> / {number(v?.expected_fields)}</span></strong><small>Matched field values</small></div>
      </div>
      <div className="pf-checks">
        <div><span>Deterministic transformation</span><Check passed={r.transformation_passed}/></div>
        <div><span>Constraints and relationships</span><Check passed={r.constraint_validation_passed}/></div>
        <div><span>Independent record verification</span><Check passed={v?.passed}/></div>
        <div><span>Independent financial reconciliation</span><Check passed={f?.passed}/></div>
      </div>
      <div className="pf-meta"><span>License-plate collisions: <strong>{number(r.license_plate_collision_count)}</strong></span><span>AI requests: <strong>{r.live_api_requests}</strong></span><span>Destination writes: <strong>{r.destination_writes}</strong></span></div>
      {r.failure&&<div className="error-banner" role="alert"><AlertCircle size={18}/>{r.failure}</div>}
      {!!r.constraint_errors.length&&<details className="vr-detail"><summary>Constraint diagnostics ({r.constraint_errors.length})</summary><ul className="pf-diagnostics">{r.constraint_errors.map((e,i)=><li key={i}>{e}</li>)}</ul></details>}
      {!!v?.error_count&&<details className="vr-detail"><summary>Record verification diagnostics ({number(v.error_count)})</summary><dl>{Object.entries(v.errors).map(([k,n])=><div key={k} className="pf-diagnostic"><dt>{k}</dt><dd>{number(n)}</dd></div>)}</dl></details>}
      <p className="vr-muted">Checks transformed values against independent synthetic rules. Does not inspect actual destination row values or approve migration.</p>
    </section>
    <section className="vr-card">
      <div className="vr-head"><div><h3>Table reconciliation</h3><p>Expected and transformed counts, verified matches, and existing destination counts.</p></div></div>
      <div className="pf-table-wrap"><table className="pf-table">
        <thead><tr><th scope="col">Destination table</th><th scope="col">Expected</th><th scope="col">Transformed</th><th scope="col">Matched</th><th scope="col">Existing</th></tr></thead>
        <tbody>{TABLES.map(t=><tr key={t}><th scope="row"><code>{t}</code></th><td>{number(r.expected_table_counts[t])}</td><td>{number(r.transformed_table_counts?.[t])}</td><td>{number(v?.table_results[t].matched_records)}</td><td>{number(r.destination_table_counts[t])}</td></tr>)}</tbody>
        <tfoot><tr><th scope="row">Total</th><td>{number(r.source_records)}</td><td>{number(r.transformed_records)}</td><td>{number(v?.matched_records)}</td><td>{number(r.destination_records)}</td></tr></tfoot>
      </table></div>
      {v&&<p className="vr-muted">Missing: {number(TABLES.reduce((n,t)=>n+v.table_results[t].missing_records,0))} · Unexpected: {number(TABLES.reduce((n,t)=>n+v.table_results[t].unexpected_records,0))} · Verification errors: {number(v.error_count)}</p>}
    </section>
    <section className="vr-card">
      <div className="vr-head"><div><h3>Financial reconciliation</h3><p>Exact integer cents · Candidate minus source expectation</p></div><Check passed={f?.passed}/></div>
      {f?<><div className="pf-table-wrap"><table className="pf-table">
        <thead><tr><th scope="col">Category</th><th scope="col">Expected (¢)</th><th scope="col">Candidate (¢)</th><th scope="col">Difference (¢)</th></tr></thead>
        <tbody>{FINANCIAL_KEYS.map(k=><tr key={k}><th scope="row">{labels[k]}</th><td>{number(f.expected_totals_cents[k])}</td><td>{number(f.candidate_totals_cents[k])}</td><td className={f.differences_cents[k]===0?'pf-green':'pf-red'}>{f.differences_cents[k]>0?'+':''}{number(f.differences_cents[k])}</td></tr>)}</tbody>
      </table></div><div className="pf-meta"><span>Invalid citations: <strong>{number(f.invalid_citations)}</strong></span><span>Invalid payments: <strong>{number(f.invalid_payments)}</strong></span><span>Citation status counts: <strong>{f.status_counts_match?'Match':'Mismatch'}</strong></span></div></>:<p className="vr-muted">Financial reconciliation did not complete.</p>}
    </section>
    <section className="vr-card">
      <div className="vr-head"><div><h3>Execution readiness</h3><p>Read-only counts of the configured ParkFlow destination.</p></div><span className="warning-pill">Blocked</span></div>
      <div className="vr-metrics pf-destination"><div><strong>{number(r.destination_records)}</strong><small>Existing destination records</small></div><div><strong>{r.destination_empty?'Empty':'Not empty'}</strong><small>Destination status</small></div></div>
      <div className="vr-notice"><LockKeyhole size={18}/><div><strong>Migration execution is not authorized</strong>
        <ul className="pf-diagnostics">{r.execution_blockers.map(b=><li key={b}>{b}</li>)}</ul><p>{r.destination_empty?'An empty destination still requires separate approval.':'Existing destination data is preserved. Do not clear or overwrite this demonstration database.'}</p></div></div>
      <Provenance candidate={r} report={r}/>
      <button type="button" className="primary-button" onClick={()=>download(result)}><Download size={16}/> Download preflight report JSON</button>
      <p className="vr-muted">Download before leaving Validate; results are temporary in the browser.</p>
    </section>
  </>
}
export function PreflightWorkspace(){
  const [candidate,setCandidate]=useState<Candidate|null>(null)
  const [version,setVersion]=useState(0)
  const [loading,setLoading]=useState(true)
  const [busy,setBusy]=useState(false)
  const [confirmed,setConfirmed]=useState(false)
  const [result,setResult]=useState<PreflightResult|null>(null)
  const [error,setError]=useState<string|null>(null)
  const pending=useRef(false)
  useEffect(()=>{
    const controller=new AbortController()
    fetchCandidate(controller.signal).then(data=>{if(!controller.signal.aborted)setCandidate(data)})
      .catch(cause=>{if(!controller.signal.aborted)setError(errorText(cause))})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false)})
    return ()=>controller.abort()
  },[version])
  function reload(){
    if(loading||pending.current)return
    if(result&&!window.confirm('Reload candidate metadata? Download the current report first if you want to keep it.'))return
    setCandidate(null);setResult(null);setConfirmed(false);setError(null);setLoading(true);setVersion(n=>n+1)
  }
  async function run(){
    if(!candidate||!confirmed||pending.current||loading||result)return
    pending.current=true;setBusy(true);setConfirmed(false);setError(null)
    try{setResult(await runPreflight(candidate,true))}
    catch(cause){setCandidate(null);setError(errorText(cause))}
    finally{pending.current=false;setBusy(false)}
  }
  return <div className="vr-workspace">
    <section className="vr-card">
      <div className="vr-head"><div><h3>Read-only dry-run validation</h3><p>Test the preserved human-reviewed candidate against current synthetic database schemas and source rows.</p></div><span className="surface-pill"><ShieldCheck size={14}/> Read only</span></div>
      <div className="pf-archive"><div><strong>Saved live revision · compiled, unapproved</strong><code>artifacts/planning/ui_live_review_compiled_v1.json</code></div>
        <button type="button" className="outline-button" disabled={loading||busy} onClick={reload}><RefreshCcw size={15}/> Reload candidate</button></div>
      <p className="vr-muted">This uses the saved archive, not unsaved mapping-editor changes. Preserve any different review before reloading metadata.</p>
      {loading?<div className="vr-loading pf-loading" role="status"><LoaderCircle size={19} className="spin"/> Checking archived candidate…</div>:
        candidate?<><div className="vr-metrics pf-candidate-metrics"><div><strong>{candidate.candidate_tables}</strong><small>Candidate tables</small></div><div><strong>{candidate.candidate_fields}</strong><small>Candidate fields</small></div><div><strong>Unapproved</strong><small>Candidate status</small></div></div><Provenance candidate={candidate}/></>:null}
      {error&&<div className="error-banner" role="alert"><AlertCircle size={18}/>{error}</div>}
      <label className="vr-check vr-confirm"><input type="checkbox" checked={confirmed} disabled={!candidate||loading||busy||!!result} onChange={e=>setConfirmed(e.target.checked)}/>
        <span>I confirm this is the intended saved synthetic candidate and authorize <strong>read-only dry-run validation only</strong>. I do not approve migration or authorize writes.</span></label>
      <button type="button" className="primary-button" disabled={!candidate||!confirmed||loading||busy||!!result} onClick={run}>{busy?<LoaderCircle size={16} className="spin"/>:<ShieldCheck size={16}/>} {busy?'Validating source snapshot…':result?'Dry-run report received':'Run dry-run validation'}</button>
      {busy&&<p className="vr-muted" role="status">Reading the source snapshot and evaluating the candidate. Keep this workspace open.</p>}
      {result&&<p className="vr-muted">To run again, download the current report, reload metadata and confirm again.</p>}
      <p className="vr-muted">No AI requests · No database writes · No automatic retries</p>
    </section>
    {result&&<Report result={result}/>}
    <div className="mapping-scope-note"><ShieldCheck size={15}/> Dry-run validation is not migration approval, execution or post-migration verification.</div>
  </div>
}
