import { useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, Download, LoaderCircle, LockKeyhole, RefreshCcw, ShieldCheck } from 'lucide-react'
import type { DatabaseSchema } from '../lib/api'
import type { ProposedInput, StructuredSuggestion } from '../lib/recorded'
import { changeOperation, columnInput, compileReview, fetchReview, fieldKey, needsCorrection, OPERATIONS, reviewBlocker } from '../lib/review'
import type { CompiledReview, Correction, Operation, ReviewSnapshot, ReviewSource } from '../lib/review'
import './ValidationWorkspace.css'
import { PreflightWorkspace } from './PreflightWorkspace'

const errorText = (cause: unknown) => cause instanceof Error ? cause.message : 'Review workspace unavailable.'
const sourceNames: Record<ReviewSource,string> = {local_live_revised:'Saved live revision',recorded_revised:'Bundled recorded revision'}

function FieldSelect({ label, value, options, onChange }: {label:string; value:string|null; options:string[]; onChange:(v:string|null)=>void}) {
  const choices = [...new Set(options)]
  return <label className="vr-label">{label}
    <select value={value ?? ''} onChange={e=>onChange(e.target.value || null)}>
      <option value="">Select…</option>
      {value && !choices.includes(value) && <option value={value}>{value} (not in current schema)</option>}
      {choices.map(o=><option key={o} value={o}>{o}</option>)}
    </select>
  </label>
}
function MappingDetails({ item }: {item:StructuredSuggestion}) {
  return <div className="vr-original">
    <p>{item.explanation || 'No explanation supplied.'}</p>
    <dl>
      <dt>Source table</dt><dd>{item.source_table ?? 'Unspecified'}</dd>
      <dt>Operation</dt><dd>{item.operation}</dd>
      <dt>Inputs</dt><dd>{item.inputs.map((i,k)=><div key={k}>{i.kind==='column' ?
        `Column: ${i.column ?? 'unspecified'}` : `Sum ${i.table ?? '?' }.${i.value_column ?? '?'} where ${i.foreign_key ?? '?'} = ${i.local_key ?? '?'}`}</div>)}</dd>
      {item.part && <><dt>Name part</dt><dd>{item.part}</dd></>}
      {item.namespace && <><dt>Namespace</dt><dd>{item.namespace}</dd></>}
      {item.enum_entries && <><dt>Enum mapping</dt><dd>{item.enum_entries.map((e,k)=><div key={k}>{e.source_value} → {e.target_value}</div>)}</dd></>}
      <dt>Model confidence</dt><dd>{Math.round(item.confidence*100)}% (not measured accuracy)</dd>
    </dl>
  </div>
}
function CorrectionEditor({ correction, schema, snapshot, onChange }: {
  correction:Correction; schema:DatabaseSchema|null; snapshot:ReviewSnapshot; onChange:(c:Correction)=>void
}) {
  const s=correction.replacement
  const tables=schema?.tables ?? []
  const columns=(table:string|null)=>tables.find(t=>t.name===table)?.columns.map(c=>c.name)??[]
  const update=(patch:Partial<StructuredSuggestion>)=>onChange({...correction,replacement:{...s,...patch,needs_review:false}})
  const setInput=(index:number,input:ProposedInput)=>update({inputs:s.inputs.map((i,k)=>k===index?input:i)})
  const changeTable=(source_table:string|null)=>update({source_table, inputs:s.inputs.map(i=>i.kind==='column'?columnInput():{...i,local_key:null})})
  return <div className="vr-editor">
    <h4>Human-reviewed replacement</h4>
    <p className="vr-muted">Changes apply only to the candidate, never the saved proposal.</p>
    <div className="vr-form-grid">
      <FieldSelect label="Source table" value={s.source_table} options={tables.map(t=>t.name)} onChange={changeTable}/>
      <label className="vr-label">Transformation
        <select value={s.operation} onChange={e=>update(changeOperation(s,e.target.value as Operation))}>
          {s.operation==='unknown' && <option value="unknown" disabled>Choose operation…</option>}
          {OPERATIONS.map(op=><option key={op} value={op}>{op}</option>)}
        </select>
      </label>
    </div>
    {s.operation!=='unknown' && <p className="vr-muted">{snapshot.supported_operations[s.operation]}</p>}
    {s.inputs.map((i,index)=>i.kind==='column'?
      <FieldSelect key={index} label={s.operation==='outstanding_cents'?(index===0?'Assessed amount column':'Adjustment amount column'):'Source column'} value={i.column} options={columns(s.source_table)} onChange={v=>setInput(index,columnInput(v))}/>:
      <div key={index} className="vr-aggregate">
        <h5>Related payments aggregate</h5>
        <div className="vr-form-grid">
          <FieldSelect label="Related table" value={i.table} options={tables.map(t=>t.name)} onChange={v=>setInput(index,{...i,table:v,value_column:null,foreign_key:null})}/>
          <FieldSelect label="Value column to sum" value={i.value_column} options={columns(i.table)} onChange={v=>setInput(index,{...i,value_column:v})}/>
          <FieldSelect label="Related foreign key" value={i.foreign_key} options={columns(i.table)} onChange={v=>setInput(index,{...i,foreign_key:v})}/>
          <FieldSelect label="Local join key" value={i.local_key} options={columns(s.source_table)} onChange={v=>setInput(index,{...i,local_key:v})}/>
        </div>
      </div>)}
    {s.operation==='split_name' && <FieldSelect label="Name part" value={s.part} options={['first','last']} onChange={v=>update({part:v as StructuredSuggestion['part']})}/>}
    {s.operation==='stable_uuid' && <label className="vr-label">Stable UUID namespace<input value={s.namespace??''} onChange={e=>update({namespace:e.target.value})}/></label>}
    {s.operation==='enum_map' && <div className="vr-enum">
      <h5>Value translations</h5>
      {(s.enum_entries??[]).map((entry,k)=><div className="vr-enum-row" key={k}>
        <label className="vr-label">Source value<input value={entry.source_value} onChange={e=>update({enum_entries:(s.enum_entries??[]).map((v,j)=>k===j?{...v,source_value:e.target.value}:v)})}/></label>
        <label className="vr-label">Destination value<input value={entry.target_value} onChange={e=>update({enum_entries:(s.enum_entries??[]).map((v,j)=>k===j?{...v,target_value:e.target.value}:v)})}/></label>
        <button className="outline-button" type="button" onClick={()=>update({enum_entries:(s.enum_entries??[]).filter((_,j)=>j!==k)})}>Remove</button>
      </div>)}
      <button className="outline-button" type="button" onClick={()=>update({enum_entries:[...(s.enum_entries??[]),{source_value:'',target_value:''}]})}>Add translation</button>
    </div>}
    {!schema && <p className="vr-muted">Source schema not loaded. Refresh the discovery workspace to access source identifiers.</p>}
    <label className="vr-label">Reason for this review decision
      <textarea rows={3} maxLength={1500} value={correction.reason} onChange={e=>onChange({...correction,reason:e.target.value})} placeholder="Explain why this mapping is correct for the synthetic business rules."/>
    </label>
  </div>
}
function downloadReview(result:CompiledReview) {
  // Keep the unapproved envelope and its audit metadata together.
  const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)+'\n'],{type:'application/json'}))
  const a=document.createElement('a')
  a.href=url
  a.download=`migrato-${result.source}-compiled-unapproved.json`
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(()=>URL.revokeObjectURL(url),1000)
}
function ResultCard({ result }: {result:CompiledReview}) {
  return <section className="vr-card vr-result" aria-label="Compilation result">
    <div className="vr-head"><div><h3><CheckCircle2 size={19}/> Candidate compiled</h3><p>Deterministic schema and relationship checks passed.</p></div><span className="warning-pill">Not approved</span></div>
    <div className="vr-metrics">
      <div><strong>{result.candidate_plan.tables.length}</strong><small>Candidate tables</small></div>
      <div><strong>{result.candidate_plan.tables.reduce((n,t)=>n+t.fields.length,0)}</strong><small>Compiled fields</small></div>
      <div><strong>{result.changes.length}</strong><small>Human decisions</small></div>
      <div><strong>0</strong><small>Destination writes</small></div>
    </div>
    <div className="vr-notice"><LockKeyhole size={18}/><div><strong>Compilation is not a dry run</strong><p>Download and preserve the compiled review as the local archive before using Dry run. Compilation does not check every source row, approve migration, or authorize database writes.</p></div></div>
    <div className="vr-plan">
      <h4>Dependency-ordered candidate</h4>
      {result.candidate_plan.tables.map((t,i)=><div key={t.target_table} className="vr-plan-row"><span>{i+1}</span><div><strong>{t.target_table}</strong><small>from {t.source_table}</small></div><span>{t.fields.length} fields</span></div>)}
    </div>
    <details className="vr-detail"><summary>Review decisions, answers and provenance</summary>
      <dl><dt>Review SHA-256</dt><dd><code>{result.review_sha256}</code></dd><dt>Plan SHA-256</dt><dd><code>{result.plan_sha256}</code></dd><dt>Proposal SHA-256</dt><dd><code>{result.proposal_sha256}</code></dd></dl>
      {result.changes.map(c=><p key={fieldKey(c)}><strong>{c.target_table}.{c.target_column}</strong>: {c.original_operation} → {c.replacement_operation}. {c.reason}</p>)}
      {result.question_answers.map(a=><p key={a.index}><strong>{a.question}</strong> — {a.answer}</p>)}
    </details>
    <button type="button" className="primary-button" onClick={()=>downloadReview(result)}><Download size={16}/> Download unapproved review JSON</button>
  </section>
}

function ReviewSession({ source, schema, onBusyChange }: {source:ReviewSource; schema:DatabaseSchema|null; onBusyChange:(busy:boolean)=>void}) {
  const [snapshot,setSnapshot]=useState<ReviewSnapshot|null>(null)
  const [loading,setLoading]=useState(true)
  const [error,setError]=useState<string|null>(null)
  const [edits,setEdits]=useState<Record<string,Correction>>({})
  const [answers,setAnswers]=useState<string[]>([])
  const [table,setTable]=useState('all')
  const [onlyFlagged,setOnlyFlagged]=useState(false)
  const [confirmed,setConfirmed]=useState(false)
  const [result,setResult]=useState<CompiledReview|null>(null)
  const [busy,setBusy]=useState(false)
  const pending=useRef(false)
  useEffect(()=>{
    const controller=new AbortController()
    fetchReview(source,controller.signal).then(data=>{
      if (controller.signal.aborted) return
      setSnapshot(data)
      setAnswers(data.proposal.questions.map(()=>''))
      setOnlyFlagged(data.proposal.suggestions.some(needsCorrection))
    }).catch(cause=>{if(!controller.signal.aborted)setError(errorText(cause))})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false)})
    return ()=>controller.abort()
  },[source])
  if(loading)return <div className="vr-card vr-loading" role="status"><LoaderCircle size={22} className="spin"/> Loading archived proposal…</div>
  if(!snapshot)return <div className="error-banner" role="alert"><AlertCircle size={18}/>{error ?? 'No proposal loaded.'}</div>
  const suggestions=snapshot.proposal.suggestions
  const corrections=Object.values(edits)
  const questionAnswers=answers.map((answer,index)=>({index,answer}))
  const blocker=reviewBlocker(snapshot,corrections,questionAnswers)
  const flagged=suggestions.filter(needsCorrection)
  const remaining=flagged.filter(s=>!edits[fieldKey(s)]).length
  const visible=suggestions.filter(s=>(table==='all'||s.target_table===table)&&(!onlyFlagged||needsCorrection(s)))
  const invalidate=()=>{setConfirmed(false);setResult(null);setError(null)}
  function startEdit(s:StructuredSuggestion) {
    const replacement=structuredClone(s)
    replacement.needs_review=false
    // Do not choose or resolve a transformation automatically.
    setEdits(old=>({...old,[fieldKey(s)]:{replacement,reason:''}}))
    invalidate()
  }
  function removeEdit(key:string) {
    setEdits(old=>Object.fromEntries(Object.entries(old).filter(([k])=>k!==key)))
    invalidate()
  }
  async function submit() {
    if(!snapshot || pending.current || !confirmed || blocker) return
    pending.current=true
    setBusy(true);onBusyChange(true);setError(null);setConfirmed(false);setResult(null)
    try {setResult(await compileReview(snapshot,corrections,questionAnswers,true))}
    catch(cause){setError(errorText(cause))}
    finally{pending.current=false;setBusy(false);onBusyChange(false)}
  }
  return <>
    <section className="vr-card">
      <div className="vr-head"><div><h3>{sourceNames[source]}</h3><p>{snapshot.model} · Synthetic parking scenario</p></div><span className="warning-pill">Review required</span></div>
      <div className="vr-metrics">
        <div><strong>{suggestions.length}</strong><small>Proposed fields</small></div>
        <div><strong>{flagged.length}</strong><small>Originally flagged</small></div>
        <div><strong>{remaining}</strong><small>Flags without edit</small></div>
        <div><strong>{answers.filter(a=>!a.trim()).length}</strong><small>Unanswered questions</small></div>
      </div>
      <details className="vr-detail"><summary>Original evidence and proposal digests</summary><dl>
        <dt>Proposal SHA-256</dt><dd><code>{snapshot.proposal_sha256}</code></dd>
        <dt>Evidence SHA-256</dt><dd><code>{snapshot.evidence_sha256}</code></dd>
        <dt>Clarification SHA-256</dt><dd><code>{snapshot.clarification_sha256}</code></dd>
        <dt>Artifact SHA-256</dt><dd><code>{snapshot.original_artifact_sha256}</code></dd>
      </dl></details>
    </section>
    <section className="vr-card">
      <div className="vr-head"><div><h3>Review field mappings</h3><p>Inspect the original proposal, then record a correction or an explicit decision for each flagged field.</p></div><span className="surface-pill">{Object.keys(edits).length} edited</span></div>
      <div className="vr-filters">
        <label className="vr-label">Destination table<select value={table} onChange={e=>setTable(e.target.value)}><option value="all">All tables</option>{[...new Set(suggestions.map(s=>s.target_table))].sort().map(t=><option key={t}>{t}</option>)}</select></label>
        <label className="vr-check"><input type="checkbox" checked={onlyFlagged} onChange={e=>setOnlyFlagged(e.target.checked)}/> Originally flagged only</label>
        <span className="vr-muted">{visible.length} shown</span>
      </div>
      <fieldset disabled={busy} className="vr-fields">
        {visible.map(item=>{
          const key=fieldKey(item), edit=edits[key]
          return <article className="vr-mapping" key={key}>
            <div className="vr-mapping-head">
              <div><small>{item.target_table}</small><strong>{item.target_column}</strong></div>
              <span className="vr-op">{edit?edit.replacement.operation:item.operation}</span>
              <span className={needsCorrection(item)?'warning-pill':'vr-neutral'}>{edit?'Edited · pending compilation':needsCorrection(item)?'Review required':'No original flag'}</span>
            </div>
            <details className="vr-detail"><summary>Inspect original mapping</summary><MappingDetails item={item}/></details>
            {edit ? <><CorrectionEditor correction={edit} schema={schema} snapshot={snapshot} onChange={c=>{setEdits(old=>({...old,[key]:c}));invalidate()}}/>
              <button type="button" className="outline-button" onClick={()=>removeEdit(key)}>Discard replacement</button></>:
              <button type="button" className="outline-button" onClick={()=>startEdit(item)}>{needsCorrection(item)?'Resolve mapping':'Edit mapping'}</button>}
          </article>
        })}
        {!visible.length&&<p className="vr-muted">No mappings match this filter.</p>}
      </fieldset>
    </section>
    <section className="vr-card">
      <div className="vr-head"><div><h3>Business questions and assumptions</h3><p>Provide explicit answers. Assumptions must also be acknowledged before compilation.</p></div></div>
      <fieldset className="vr-fields" disabled={busy}>
        {snapshot.proposal.questions.length?snapshot.proposal.questions.map((q,index)=><label className="vr-label vr-question" key={index}><strong>{q}</strong>
          <textarea rows={3} maxLength={1500} value={answers[index]} onChange={e=>{setAnswers(old=>old.map((a,j)=>j===index?e.target.value:a));invalidate()}} placeholder="Enter the authoritative synthetic business requirement."/>
        </label>):<p className="vr-muted">No outstanding questions in this proposal.</p>}
        {snapshot.proposal.assumptions.length?<ul className="vr-assumptions">{snapshot.proposal.assumptions.map((a,i)=><li key={i}>{a}</li>)}</ul>:<p className="vr-muted">No assumptions reported.</p>}
      </fieldset>
    </section>
    <section className="vr-card">
      <div className="vr-head"><div><h3>Validate and compile</h3><p>Recheck the live schema and aggregate evidence, then compile the reviewed fields into a candidate plan.</p></div><ShieldCheck size={22}/></div>
      <label className="vr-check vr-confirm"><input type="checkbox" checked={confirmed} disabled={busy||!!blocker||!schema||!!result} onChange={e=>setConfirmed(e.target.checked)}/>
        <span>I reviewed the complete proposal (including hidden fields), corrections, answers and assumptions for <strong>mapping review only</strong>. I do not approve migration or authorize execution.</span>
      </label>
      {blocker && <p className="vr-muted" role="status">{blocker}</p>}
      {!schema && <p className="vr-muted">Live source metadata must be loaded before compilation.</p>}
      {error&&<div className="error-banner" role="alert"><AlertCircle size={18}/>{error}</div>}
      <button type="button" className="primary-button" disabled={busy||!confirmed||!!blocker||!schema||!!result} onClick={submit}>{busy?<LoaderCircle size={16} className="spin"/>:<ShieldCheck size={16}/>} {busy?'Compiling candidate…':'Validate and compile candidate'}</button>
      <p className="vr-muted">0 AI requests · No database writes · No automatic retries</p>
    </section>
    {result&&<ResultCard result={result}/>}
  </>
}

function HumanReviewWorkspace({schema}: {schema:DatabaseSchema|null}) {
  const [source,setSource]=useState<ReviewSource>('local_live_revised')
  const [session,setSession]=useState(0)
  const [busy,setBusy]=useState(false)
  function reset(next:ReviewSource) {
    if(busy || !window.confirm('Load a fresh review? Unsaved edits and any displayed compilation result will be discarded.'))return
    setSource(next)
    setSession(n=>n+1)
  }
  return <div className="vr-workspace">
    <section className="vr-card vr-source">
      <div className="vr-head"><div><h3>Human mapping review</h3><p>Choose preserved synthetic evidence. No new AI request is made.</p></div><span className="surface-pill"><LockKeyhole size={14}/> Review only</span></div>
      <div className="vr-filters">
        <label className="vr-label">Proposal source<select disabled={busy} value={source} onChange={e=>reset(e.target.value as ReviewSource)}>
          <option value="local_live_revised">Saved live revision (local archive)</option><option value="recorded_revised">Bundled recorded revision</option>
        </select></label>
        <button type="button" className="outline-button" disabled={busy} onClick={()=>reset(source)}><RefreshCcw size={15}/> Reload proposal</button>
      </div>
      <p className="vr-muted">This session is temporary. Download the compiled review before leaving Validate or reloading the page.</p>
    </section>
    <ReviewSession key={source+':'+session} source={source} schema={schema} onBusyChange={setBusy}/>
    <div className="mapping-scope-note"><ShieldCheck size={15}/> Mapping review only. Use Dry run to validate the preserved archive; execution remains locked.</div>
  </div>
}

export function ValidationWorkspace({schema}: {schema:DatabaseSchema|null}) {
  const [mode,setMode]=useState<'review'|'preflight'>('review')
  const [opened,setOpened]=useState(false)
  return <div className="vr-workspace">
    <div className="vr-mode-switch" role="group" aria-label="Validation workspace">
      <button type="button" className="outline-button" aria-pressed={mode==='review'} onClick={()=>setMode('review')}><ShieldCheck size={16}/> Human mapping review</button>
      <button type="button" className="outline-button" aria-pressed={mode==='preflight'} onClick={()=>{setOpened(true);setMode('preflight')}}><CheckCircle2 size={16}/> Dry run</button>
    </div>
    <div className="vr-panel" hidden={mode!=='review'}><HumanReviewWorkspace schema={schema}/></div>
    {opened&&<div className="vr-panel" hidden={mode!=='preflight'}><PreflightWorkspace/></div>}
  </div>
}
