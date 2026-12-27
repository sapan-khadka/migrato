import assert from 'node:assert/strict'
import { test } from 'node:test'
import { fetchReview, compileReview, changeOperation, reviewBlocker, OPERATIONS, columnInput, sumInput } from '../src/lib/review.ts'

const digest = 'a'.repeat(64)
const source = 'local_live_revised'
const scope = {synthetic:true, approved:false, migration_execution_authorized:false, live_api_requests:0, destination_writes:0}
const common = {source, scenario:'parking_clean_v1', proposal_sha256:digest,evidence_sha256:digest,clarification_sha256:digest}
const field = {target_table:'registered_vehicles',target_column:'license_plate',source_table:'tbl_prk_veh',
  operation:'copy',inputs:[columnInput('plt_no')],part:null,namespace:null,enum_entries:null,
  explanation:'Synthetic fixture',needs_review:true,confidence:.8}
const snapshot = {...scope,...common, mode:'human_mapping_review',model:'test-model',original_artifact_sha256:digest,
  supported_operations:Object.fromEntries(OPERATIONS.map(op=>[op,'Test description'])),
  proposal:{suggestions:[field,...Array.from({length:29},(_,i)=>({...field,target_column:'fixture_'+i,needs_review:false}))],
    questions:['How should the plate be normalized?'],assumptions:['Synthetic data only']}}
const replacement = {...changeOperation(field,'normalize_plate'),needs_review:false}
const correction = {replacement,reason:'Trim and uppercase the plate.'}
const answer = {index:0,answer:'Use normalize_plate.'}
const reviewed = {...snapshot.proposal,questions:[],suggestions:[{...replacement,explanation:'Human review: '+correction.reason},...snapshot.proposal.suggestions.slice(1)]}
const result = {...scope,...common,mode:'human_review_compilation',status:'compiled_unapproved',
  confirmed_by:'local_demo_user',confirmation_scope:'mapping_review_only',
  changes:[{target_table:field.target_table,target_column:field.target_column,original_operation:'copy',replacement_operation:'normalize_plate',reason:correction.reason}],
  question_answers:[{...answer,question:snapshot.proposal.questions[0]}],reviewed_draft:reviewed,
  schema_validation_passed:true,dry_run_performed:false,plan_sha256:digest,review_sha256:digest,
  candidate_plan:{version:'1.0',planner:'ai',tables:[{source_table:field.source_table,target_table:field.target_table,
    fields:reviewed.suggestions.map(s=>({target_column:s.target_column,operation:s.operation,inputs:[{kind:'column',column:'plt_no'}],part:null,namespace:null,mapping:null}))}]}}

function mock(t,value,status=200) {
  const calls=[]
  t.mock.method(globalThis,'fetch',async (path,init)=>{
    calls.push({path,init})
    return new Response(JSON.stringify(value),{status})
  })
  return calls
}
test('review source is a GET-only archive read',async t=>{
  const calls=mock(t,snapshot)
  assert.deepEqual(await fetchReview(source),snapshot)
  assert.equal(calls[0].path,'/api/planning/review/local_live_revised')
  assert.equal(calls[0].init.method,'GET')
})
test('rejects unsafe archive scope',async t=>{
  mock(t,{...snapshot,migration_execution_authorized:true})
  await assert.rejects(fetchReview(source),/safety checks/)
})
test('rejects duplicate and missing coverage',async t=>{
  mock(t,{...snapshot,proposal:{...snapshot.proposal,suggestions:[...snapshot.proposal.suggestions.slice(0,29),field]}})
  await assert.rejects(fetchReview(source),/safety checks/)
})
test('rejects wrong source and unsupported source without a request',async t=>{
  const calls=mock(t,snapshot)
  await assert.rejects(fetchReview('recorded_revised'),/safety checks/)
  await assert.rejects(fetchReview('unknown'),/Unsupported/)
  assert.equal(calls.length,1)
})
test('operation changes preserve source column and clear incompatible parameters',()=>{
  const updated=changeOperation({...field,namespace:'legacy',part:'first',enum_entries:[{source_value:'a',target_value:'b'}]},'normalize_plate')
  assert.equal(updated.inputs[0].column,'plt_no')
  assert.equal(updated.namespace,null)
  assert.equal(updated.part,null)
  assert.equal(updated.enum_entries,null)
  assert.equal(field.operation,'copy')
})
test('aggregate transformation uses two columns and one sum',()=>{
  const s=changeOperation(field,'outstanding_cents')
  assert.deepEqual(s.inputs,[columnInput('plt_no'),columnInput(),sumInput()])
})
test('rejects unconfirmed request and missing resolutions before fetch',async t=>{
  const calls=mock(t,result)
  await assert.rejects(compileReview(snapshot,[correction],[answer],false),/confirmation/)
  await assert.rejects(compileReview(snapshot,[],[answer],true),/flagged/)
  await assert.rejects(compileReview(snapshot,[correction],[],true),/question/)
  assert.equal(calls.length,0)
})
test('rejects duplicate decisions, missing parameters and empty reason',()=>{
  assert.ok(reviewBlocker(snapshot,[correction,correction],[answer]))
  assert.ok(reviewBlocker(snapshot,[{...correction,reason:'  '}],[answer]))
  assert.ok(reviewBlocker(snapshot,[{...correction,replacement:{...replacement,operation:'stable_uuid'}}],[answer]))
  assert.ok(reviewBlocker(snapshot,[correction],[answer,answer]))
  assert.equal(reviewBlocker(snapshot,[correction],[answer]),null)
})
test('one confirmed POST is bound to exact archived proposal and human decisions',async t=>{
  const calls=mock(t,result)
  assert.deepEqual(await compileReview(snapshot,[correction],[answer],true),result)
  assert.equal(calls.length,1)
  assert.equal(calls[0].path,'/api/planning/review/local_live_revised/validate')
  assert.equal(calls[0].init.method,'POST')
  assert.deepEqual(JSON.parse(calls[0].init.body),{scenario:'parking_clean_v1',proposal_sha256:digest,confirmed:true,corrections:[correction],question_answers:[answer]})
})
test('bundled recorded proposal can compile without corrections after confirmation',async t=>{
  const clean={...snapshot,source:'recorded_revised',proposal:{...snapshot.proposal,questions:[],suggestions:snapshot.proposal.suggestions.map(s=>({...s,needs_review:false}))}}
  const cleanResult={...result,source:'recorded_revised',changes:[],question_answers:[],reviewed_draft:clean.proposal,candidate_plan:{...result.candidate_plan,tables:[{...result.candidate_plan.tables[0],fields:result.candidate_plan.tables[0].fields.map(f=>({...f,operation:'copy'}))}]}}
  const calls=mock(t,cleanResult)
  assert.deepEqual(await compileReview(clean,[],[],true),cleanResult)
  assert.equal(calls[0].path,'/api/planning/review/recorded_revised/validate')
})
test('rejects authorized response or completed dry run',async t=>{
  for(const unsafe of [{approved:true},{migration_execution_authorized:true},{destination_writes:1},{live_api_requests:1},{dry_run_performed:true}]){
    const calls=mock(t,{...result,...unsafe})
    await assert.rejects(compileReview(snapshot,[correction],[answer],true),/safety/)
    assert.equal(calls.length,1)
  }
})
test('rejects provenance mismatch and changed human decision',async t=>{
  for(const unsafe of [{proposal_sha256:'b'.repeat(64)},{question_answers:[{...answer,answer:'Different',question:snapshot.proposal.questions[0]}]}]){
    mock(t,{...result,...unsafe})
    await assert.rejects(compileReview(snapshot,[correction],[answer],true),/safety/)
  }
})
test('rejects candidate mappings that do not match the reviewed draft',async t=>{
  const wrong=structuredClone(result)
  wrong.candidate_plan.tables[0].fields[0].operation='copy'
  mock(t,wrong)
  await assert.rejects(compileReview(snapshot,[correction],[answer],true),/safety/)
})
test('stale evidence does not retry and server body is not echoed',async t=>{
  const calls=mock(t,{detail:'PRIVATE_SENTINEL'},409)
  await assert.rejects(compileReview(snapshot,[correction],[answer],true),e=>e.message.includes('evidence changed')&&!e.message.includes('PRIVATE_SENTINEL'))
  assert.equal(calls.length,1)
})
test('invalid JSON is rejected without displaying raw response content',async t=>{
  t.mock.method(globalThis,'fetch',async()=>new Response('PRIVATE_SENTINEL'))
  await assert.rejects(fetchReview(source),e=>e.message.includes('invalid JSON')&&!e.message.includes('PRIVATE_SENTINEL'))
})
