const ROOT = '/api/planning/preflight'
export const TABLES = ['account_holders','registered_vehicles','citations','parking_passes','transactions'] as const
export const FINANCIAL_KEYS = ['assessed','adjustments','payments','outstanding'] as const
type Counts = Record<typeof TABLES[number],number>
type Money = Record<typeof FINANCIAL_KEYS[number],number>
export type Candidate = {
  scenario:'parking_clean_v1'; source:'local_live_revised'; mode:'read_only_preflight'
  synthetic:true; approved:false; migration_execution_authorized:false; live_api_requests:0; destination_writes:0
  artifact_sha256:string; review_sha256:string; plan_sha256:string; proposal_sha256:string; evidence_sha256:string
  candidate_tables:5; candidate_fields:30
}
type TableCheck = {expected_records:number; actual_records:number; matched_records:number; missing_records:number; unexpected_records:number}
type Verification = {
  passed:boolean; expected_records:number; actual_records:number; matched_records:number
  expected_fields:number; matched_fields:number; table_results:Record<typeof TABLES[number],TableCheck>
  error_count:number; errors:Record<string,number>
}
type Finance = {
  passed:boolean; expected_totals_cents:Money; candidate_totals_cents:Money; differences_cents:Money
  invalid_citations:number; invalid_payments:number; status_counts_match:boolean
}
export type PreflightReport = Candidate & {
  status:'dry_run_passed'|'dry_run_failed'; dry_run_performed:true
  source_snapshot_sha256:string; preflight_sha256:string; source_records:number; expected_table_counts:Counts
  transformed_records:number|null; transformed_table_counts:Counts|null; transformation_passed:boolean
  constraint_validation_passed:boolean|null; constraint_errors:string[]; license_plate_collision_count:number|null
  record_verification:Verification|null; financial_reconciliation:Finance|null; dry_run_passed:boolean
  failure:string|null; elapsed_seconds:number; destination_table_counts:Counts; destination_records:number
  destination_empty:boolean; execution_blockers:string[]
}
export type PreflightResult = {report:PreflightReport; rawJson:string}
const digest = (v:unknown) => typeof v==='string' && /^[a-f0-9]{64}$/.test(v)
const integer = (v:unknown):v is number => typeof v==='number' && Number.isSafeInteger(v)
const count = (v:unknown):v is number => integer(v)&&v>=0
const bool = (v:unknown):v is boolean => typeof v==='boolean'
const object = (v:unknown):v is Record<string,unknown> => !!v&&typeof v==='object'&&!Array.isArray(v)
const keys = (v:unknown,k:readonly string[]):v is Record<string,unknown> => object(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x))
const strings = (v:unknown):v is string[] => Array.isArray(v)&&v.every(x=>typeof x==='string')
const counts = (v:unknown):v is Counts => keys(v,TABLES)&&TABLES.every(t=>count(v[t]))
const money = (v:unknown):v is Money => keys(v,FINANCIAL_KEYS)&&FINANCIAL_KEYS.every(k=>integer(v[k]))
const sum = (v:Record<string,number>) => Object.values(v).reduce((a,b)=>a+b,0)
const DIGESTS = ['artifact_sha256','review_sha256','plan_sha256','proposal_sha256','evidence_sha256'] as const
const CANDIDATE_KEYS = ['scenario','source','mode','synthetic','approved','migration_execution_authorized','live_api_requests','destination_writes','candidate_tables','candidate_fields',...DIGESTS]
const REPORT_KEYS = [...CANDIDATE_KEYS,'status','dry_run_performed','source_snapshot_sha256','preflight_sha256','source_records','expected_table_counts','transformed_records','transformed_table_counts','transformation_passed','constraint_validation_passed','constraint_errors','license_plate_collision_count','record_verification','financial_reconciliation','dry_run_passed','failure','elapsed_seconds','destination_table_counts','destination_records','destination_empty','execution_blockers']
function safeScope(v:unknown):v is Candidate {
  return object(v)&&v.scenario==='parking_clean_v1'&&v.source==='local_live_revised'&&v.mode==='read_only_preflight'&&
    v.synthetic===true&&v.approved===false&&v.migration_execution_authorized===false&&
    v.live_api_requests===0&&v.destination_writes===0&&v.candidate_tables===5&&v.candidate_fields===30&&DIGESTS.every(k=>digest(v[k]))
}
export function checkCandidate(v:unknown):Candidate {
  if(!keys(v,CANDIDATE_KEYS)||!safeScope(v))throw new Error('Archived candidate failed safety or provenance checks.')
  return v
}
export function validVerification(v:unknown,expected:Counts,actual:Counts):v is Verification {
  if(!keys(v,['passed','expected_records','actual_records','matched_records','expected_fields','matched_fields','table_results','error_count','errors'])||
    !bool(v.passed)||!['expected_records','actual_records','matched_records','expected_fields','matched_fields','error_count'].every(k=>count(v[k]))||
    !keys(v.table_results,TABLES)||!object(v.errors)||!Object.values(v.errors).every(count))return false
  const r=v as unknown as Verification
  if(r.expected_records!==sum(expected)||r.actual_records!==sum(actual)||r.matched_records>Math.min(r.actual_records,r.expected_records)||
    r.matched_fields>r.expected_fields||r.error_count!==sum(r.errors))return false
  let matched=0
  for(const t of TABLES){
    const x=r.table_results[t]
    const fields=['expected_records','actual_records','matched_records','missing_records','unexpected_records'] as const
    if(!keys(x,fields)||!fields.every(k=>count(x[k]))||x.expected_records!==expected[t]||x.actual_records!==actual[t]||
      x.matched_records>Math.min(x.expected_records,x.actual_records)||x.missing_records>x.expected_records||x.unexpected_records>x.actual_records)return false
    if(r.passed&&(x.expected_records!==x.actual_records||x.matched_records!==x.expected_records||x.missing_records!==0||x.unexpected_records!==0))return false
    matched+=x.matched_records
  }
  return matched===r.matched_records&&r.passed===(r.error_count===0)&&
    (!r.passed||(r.matched_records===r.expected_records&&r.matched_fields===r.expected_fields))
}
export function validFinance(v:unknown):v is Finance {
  if(!keys(v,['passed','expected_totals_cents','candidate_totals_cents','differences_cents','invalid_citations','invalid_payments','status_counts_match'])||
    !bool(v.passed)||!bool(v.status_counts_match)||!count(v.invalid_citations)||!count(v.invalid_payments)||
    !money(v.expected_totals_cents)||!money(v.candidate_totals_cents)||!money(v.differences_cents))return false
  const r=v as unknown as Finance
  return FINANCIAL_KEYS.every(k=>r.candidate_totals_cents[k]-r.expected_totals_cents[k]===r.differences_cents[k])&&
    r.passed===(FINANCIAL_KEYS.every(k=>r.differences_cents[k]===0)&&r.invalid_citations===0&&r.invalid_payments===0&&r.status_counts_match)
}
export function checkReport(v:unknown,candidate:Candidate):PreflightReport {
  function fail():never {throw new Error('Dry-run response failed safety, provenance or consistency checks.')}
  checkCandidate(candidate)
  if(!keys(v,REPORT_KEYS)||!safeScope(v)||!DIGESTS.every(k=>v[k]===candidate[k]))fail()
  const r=v as unknown as PreflightReport
  if(r.dry_run_performed!==true||!digest(r.preflight_sha256)||!digest(r.source_snapshot_sha256)||
    !count(r.source_records)||!counts(r.expected_table_counts)||r.source_records!==sum(r.expected_table_counts)||
    !counts(r.destination_table_counts)||!count(r.destination_records)||r.destination_records!==sum(r.destination_table_counts)||
    r.destination_empty!==(r.destination_records===0)||!bool(r.transformation_passed)||!bool(r.dry_run_passed)||
    !strings(r.constraint_errors)||!strings(r.execution_blockers)||(r.failure!==null&&typeof r.failure!=='string')||
    typeof r.elapsed_seconds!=='number'||!Number.isFinite(r.elapsed_seconds)||r.elapsed_seconds<0)fail()
  if(r.transformation_passed){
    if(!counts(r.transformed_table_counts)||!count(r.transformed_records)||r.transformed_records!==sum(r.transformed_table_counts)||
      !bool(r.constraint_validation_passed)||(r.license_plate_collision_count!==null&&!count(r.license_plate_collision_count))||
      r.constraint_validation_passed!==(r.constraint_errors.length===0)||
      (r.constraint_validation_passed&&(r.license_plate_collision_count!==0||TABLES.some(t=>r.transformed_table_counts?.[t]!==r.expected_table_counts[t]))))fail()
    if(r.record_verification!==null&&!validVerification(r.record_verification,r.expected_table_counts,r.transformed_table_counts))fail()
    if(r.financial_reconciliation!==null&&!validFinance(r.financial_reconciliation))fail()
  }else if(r.transformed_records!==null||r.transformed_table_counts!==null||r.constraint_validation_passed!==null||
    r.license_plate_collision_count!==null||r.record_verification!==null||r.financial_reconciliation!==null||r.constraint_errors.length!==0||!r.failure)fail()
  const passed=r.transformation_passed&&r.constraint_validation_passed===true&&r.record_verification?.passed===true&&r.financial_reconciliation?.passed===true
  if(r.dry_run_passed!==passed||r.status!==(passed?'dry_run_passed':'dry_run_failed')||(passed&&r.failure!==null))fail()
  const blockers=[...(!passed?['Dry-run checks failed.']:[]),...(!r.destination_empty?['Configured destination is not empty.']:[]),'Separate execution approval is required.']
  if(JSON.stringify(r.execution_blockers)!==JSON.stringify(blockers))fail()
  return r
}
async function request(path:string,body?:object,signal?:AbortSignal) {
  let res:Response
  try{
    res=await fetch(ROOT+path,{method:body?'POST':'GET',cache:'no-store',signal,
      headers:{Accept:'application/json',...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})})
  }catch{throw new Error('Preflight API unavailable. Check the local backend. No automatic retry was made.')}
  if(!res.ok){
    const messages:Record<number,string>={
      404:'Preflight API not found. Restart the updated backend.',
      409:'Candidate or database evidence changed, or another preflight is running. Reload candidate metadata before trying again.',
      422:'Preflight rejected. Check source snapshot limits and reviewed candidate.',
      503:body?'Read-only preflight unavailable. Check local database connections.':'Saved reviewed candidate unavailable or invalid. Check artifacts/planning/ui_live_review_compiled_v1.json.',
    }
    throw new Error(messages[res.status]??'Preflight request failed. No automatic retry was made.')
  }
  try{const rawJson=await res.text();return {value:JSON.parse(rawJson) as unknown,rawJson}}
  catch{throw new Error('Invalid JSON returned by preflight API.')}
}
export async function fetchCandidate(signal?:AbortSignal):Promise<Candidate>{
  return checkCandidate((await request('/candidate',undefined,signal)).value)
}
export async function runPreflight(candidate:Candidate,confirmed:boolean):Promise<PreflightResult>{
  checkCandidate(candidate)
  if(confirmed!==true)throw new Error('Explicit read-only dry-run confirmation is required.')
  const {value,rawJson}=await request('/run',{scenario:candidate.scenario,artifact_sha256:candidate.artifact_sha256,
    review_sha256:candidate.review_sha256,plan_sha256:candidate.plan_sha256,confirmed:true})
  return {report:checkReport(value,candidate),rawJson}
}
