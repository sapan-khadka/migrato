import assert from 'node:assert/strict'
import {test} from 'node:test'
import {fetchCandidate,runPreflight,checkCandidate,checkReport,TABLES,FINANCIAL_KEYS} from '../src/lib/preflight.ts'
const sha='a'.repeat(64)
const candidate={scenario:'parking_clean_v1',source:'local_live_revised',mode:'read_only_preflight',synthetic:true,
  artifact_sha256:sha,review_sha256:sha,plan_sha256:sha,proposal_sha256:sha,evidence_sha256:sha,
  candidate_tables:5,candidate_fields:30,approved:false,migration_execution_authorized:false,live_api_requests:0,destination_writes:0}
const counts=Object.fromEntries(TABLES.map(t=>[t,2]))
const money={assessed:1000,adjustments:100,payments:500,outstanding:400}
const report={...candidate,status:'dry_run_passed',dry_run_performed:true,source_snapshot_sha256:sha,preflight_sha256:sha,
  source_records:10,expected_table_counts:counts,transformed_records:10,transformed_table_counts:counts,
  transformation_passed:true,constraint_validation_passed:true,constraint_errors:[],license_plate_collision_count:0,
  record_verification:{passed:true,expected_records:10,actual_records:10,matched_records:10,expected_fields:60,matched_fields:60,
    error_count:0,errors:{},table_results:Object.fromEntries(TABLES.map(t=>[t,{expected_records:2,actual_records:2,
      matched_records:2,missing_records:0,unexpected_records:0}]))},
  financial_reconciliation:{passed:true,expected_totals_cents:{...money},candidate_totals_cents:{...money},
    differences_cents:Object.fromEntries(FINANCIAL_KEYS.map(k=>[k,0])),invalid_citations:0,invalid_payments:0,status_counts_match:true},
  dry_run_passed:true,failure:null,elapsed_seconds:0.25,destination_table_counts:counts,destination_records:10,destination_empty:false,
  execution_blockers:['Configured destination is not empty.','Separate execution approval is required.']}
function mock(t,value,status=200,raw=JSON.stringify(value)){
  const calls=[]
  t.mock.method(globalThis,'fetch',async(path,init)=>{calls.push({path,init});return new Response(raw,{status})})
  return calls
}
function changed(fn){const d=structuredClone(report);fn(d);return d}
function reject(fn){assert.throws(()=>checkReport(changed(fn),candidate),/checks/)}
function failed(d){d.dry_run_passed=false;d.status='dry_run_failed';d.execution_blockers.unshift('Dry-run checks failed.')}
test('candidate metadata is GET only',async t=>{
  const calls=mock(t,candidate);assert.deepEqual(await fetchCandidate(),candidate)
  assert.equal(calls.length,1);assert.equal(calls[0].path,'/api/planning/preflight/candidate')
  assert.equal(calls[0].init.method,'GET');assert.equal(calls[0].init.body,undefined)
})
test('unsafe candidate rejected',()=>{
  for(const update of [{approved:true},{migration_execution_authorized:true},{live_api_requests:1},{destination_writes:1},
    {synthetic:false},{scenario:'other'},{source:'recorded_revised'},{artifact_sha256:'invalid'},{candidate_tables:4},{candidate_fields:29}])
    assert.throws(()=>checkCandidate({...candidate,...update}),/checks/)
})
test('no explicit confirmation means no POST',async t=>{
  const calls=mock(t,report)
  for(const x of [false,1,'true',undefined])await assert.rejects(runPreflight(candidate,x),/confirmation/)
  assert.equal(calls.length,0)
})
test('unsafe candidate cannot trigger POST',async t=>{
  const calls=mock(t,report);await assert.rejects(runPreflight({...candidate,approved:true},true),/checks/)
  assert.equal(calls.length,0)
})
test('one confirmed POST binds archive, review, plan and preserves raw JSON',async t=>{
  const raw=JSON.stringify(report).replace('"elapsed_seconds":0.25','"elapsed_seconds":0.2500')
  const calls=mock(t,report,200,raw),result=await runPreflight(candidate,true)
  assert.deepEqual(result.report,report);assert.equal(result.rawJson,raw);assert.equal(calls.length,1)
  assert.equal(calls[0].path,'/api/planning/preflight/run');assert.equal(calls[0].init.method,'POST')
  assert.deepEqual(JSON.parse(calls[0].init.body),{scenario:candidate.scenario,artifact_sha256:sha,review_sha256:sha,plan_sha256:sha,confirmed:true})
})
test('passing nonempty destination still locked',()=>{
  const r=checkReport(report,candidate)
  assert.equal(r.dry_run_passed,true);assert.equal(r.destination_empty,false);assert.equal(r.migration_execution_authorized,false)
})
test('empty destination still requires explicit separate approval',()=>{
  const r=changed(d=>{d.destination_table_counts=Object.fromEntries(TABLES.map(t=>[t,0]));d.destination_records=0
    d.destination_empty=true;d.execution_blockers=['Separate execution approval is required.']})
  assert.equal(checkReport(r,candidate).migration_execution_authorized,false)
})
test('reject altered provenance or unsafe scope',()=>{
  for(const update of [{plan_sha256:'b'.repeat(64)},{proposal_sha256:'b'.repeat(64)},{evidence_sha256:'b'.repeat(64)},
    {artifact_sha256:'b'.repeat(64)},{review_sha256:'b'.repeat(64)},{approved:true},{migration_execution_authorized:true},
    {live_api_requests:1},{destination_writes:1},{preflight_sha256:'bad'},{dry_run_performed:false}])
    assert.throws(()=>checkReport({...report,...update},candidate),/checks/)
})
test('reject missing tables and inconsistent row totals',()=>{
  reject(d=>delete d.expected_table_counts.citations);reject(d=>d.source_records=11);reject(d=>d.transformed_records=11);reject(d=>d.destination_records=0)
})
test('reject invalid numeric metrics',()=>{
  reject(d=>d.source_records=-1);reject(d=>d.destination_table_counts.citations=1.5);reject(d=>d.elapsed_seconds=-1);reject(d=>d.record_verification.matched_fields=61)
})
test('reject contradictory pass and constraint claims',()=>{
  reject(d=>d.license_plate_collision_count=1);reject(d=>d.constraint_validation_passed=false)
  reject(d=>d.constraint_errors=['broken foreign key']);reject(d=>d.record_verification.matched_records=9)
  reject(d=>d.record_verification.matched_fields=59);reject(d=>d.record_verification.table_results.citations.matched_records=1)
})
test('reject contradictory financial claims',()=>{
  reject(d=>d.financial_reconciliation.differences_cents.assessed=1);reject(d=>d.financial_reconciliation.invalid_payments=1);reject(d=>d.financial_reconciliation.status_counts_match=false)
})
test('reject false emptiness or missing approval blocker',()=>{
  reject(d=>d.destination_empty=true);reject(d=>d.execution_blockers=[]);reject(d=>d.execution_blockers=['Configured destination is not empty.'])
})
test('failed constraints preserve diagnostics',()=>{
  const r=changed(d=>{failed(d);d.constraint_validation_passed=false;d.constraint_errors=['Normalized license-plate/state collisions.'];d.license_plate_collision_count=1})
  assert.equal(checkReport(r,candidate).license_plate_collision_count,1)
})
test('transformation failure permits null downstream metrics',()=>{
  const r=changed(d=>{failed(d);Object.assign(d,{transformation_passed:false,transformed_records:null,transformed_table_counts:null,
    constraint_validation_passed:null,license_plate_collision_count:null,record_verification:null,financial_reconciliation:null,failure:'Transformation failed.'})})
  assert.equal(checkReport(r,candidate).record_verification,null)
})
test('financial failure preserves actual cent differences',()=>{
  const r=changed(d=>{failed(d);d.financial_reconciliation.candidate_totals_cents.assessed+=100
    d.financial_reconciliation.differences_cents.assessed=100;d.financial_reconciliation.passed=false})
  assert.equal(checkReport(r,candidate).financial_reconciliation.differences_cents.assessed,100)
})
test('incomplete independent check remains failed',()=>{
  const r=changed(d=>{failed(d);d.record_verification=null;d.failure='Independent record verification could not complete.'})
  assert.equal(checkReport(r,candidate).record_verification,null)
})
test('HTTP errors do not retry or expose raw body',async t=>{
  const calls=mock(t,{detail:'PRIVATE_SENTINEL'},409)
  await assert.rejects(runPreflight(candidate,true),e=>/Reload candidate/.test(e.message)&&!e.message.includes('PRIVATE_SENTINEL'))
  assert.equal(calls.length,1)
})
test('missing archive includes controlled guidance',async t=>{
  const calls=mock(t,{detail:'PRIVATE_SENTINEL'},503);await assert.rejects(fetchCandidate(),/ui_live_review_compiled_v1.json/);assert.equal(calls.length,1)
})
test('malformed JSON rejected',async t=>{
  const calls=mock(t,null,200,'not-json');await assert.rejects(runPreflight(candidate,true),/Invalid JSON/);assert.equal(calls.length,1)
})
