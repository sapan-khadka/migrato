import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  checkDestination, fetchDestination, fetchExecutionStatus, freshExecutionPreflight,
  approveExecution, executeApproved, verifyDestination, downloadEvidence, EXECUTION_TABLES,
} from '../src/lib/execution.ts'

const sha = c => c.repeat(64)
const candidate = {
  scenario: 'parking_clean_v1', source: 'local_live_revised', mode: 'read_only_preflight',
  synthetic: true, approved: false, migration_execution_authorized: false,
  live_api_requests: 0, destination_writes: 0, candidate_tables: 5, candidate_fields: 30,
  artifact_sha256: sha('a'), review_sha256: sha('b'), plan_sha256: sha('c'),
  proposal_sha256: sha('d'), evidence_sha256: sha('e'),
}
const destination = {host:'127.0.0.1',port:15435,database:'migrato_execution',user:'execution_writer',schema:'public'}
const identity = {...destination,database_oid:'16384',role_oid:'16458',server_started:'1798421437.085610',
  table_oids:Object.fromEntries(EXECUTION_TABLES.map((t,i)=>[t,String(16400+i)]))}
const counts = {account_holders:1000,registered_vehicles:1500,citations:3500,parking_passes:1500,transactions:2500}
const empty = Object.fromEntries(EXECUTION_TABLES.map(x=>[x,0]))
const now = new Date().toISOString()
const expires = new Date(Date.now()+900_000).toISOString()
const safe = {scenario:candidate.scenario,synthetic:true,migration_execution_authorized:false,live_api_requests:0,destination_writes:0}
const observation = {...safe,mode:'read_only_destination_observation',status:'populated_destination',
  destination,destination_identity:identity,destination_sha256:sha('f'),destination_table_counts:counts,
  destination_records:10000,destination_empty:false,historical_commit_proven:false,execution_enabled:false,observed_at_utc:now}
const enabled = {...observation,status:'empty_destination',destination_table_counts:empty,destination_records:0,destination_empty:true,execution_enabled:true}
const status = {scenario:candidate.scenario,destination,live_api_requests:0,destination_writes:0,
  migration_execution_authorized:false,pending_preflight:true,active_approval:false,execution_available:false,
  execution_completed:false,committed_records:0,postcommit_verification_pending:false,approval_storage:'server_process_memory'}
const active = {...status,pending_preflight:false,active_approval:true,execution_available:true}
const records = {passed:true,expected_records:10000,actual_records:10000,matched_records:10000,
  expected_fields:63000,matched_fields:63000,error_count:0,errors:{},
  table_results:Object.fromEntries(Object.entries(counts).map(([t,n])=>[t,{expected_records:n,actual_records:n,matched_records:n,missing_records:0,unexpected_records:0}]))}
const totals = {assessed:25701000,adjustments:3427500,payments:12086987,outstanding:10186513}
const finance = {passed:true,expected_totals_cents:{...totals},candidate_totals_cents:{...totals},
  differences_cents:{assessed:0,adjustments:0,payments:0,outstanding:0},invalid_citations:0,invalid_payments:0,status_counts_match:true}
const preflight = {...candidate,mode:'isolated_execution_preparation',destination,destination_identity:identity,
  status:'ready_for_approval',preflight_sha256:sha('1'),source_snapshot_sha256:sha('2'),destination_sha256:sha('f'),
  destination_records:0,destination_empty:true,destination_table_counts:empty,source_records:10000,
  expected_table_counts:counts,transformed_table_counts:counts,transformed_records:10000,
  approval_eligible:true,dry_run_passed:true,dry_run_performed:true,transformation_passed:true,
  constraint_validation_passed:true,constraint_errors:[],license_plate_collision_count:0,
  record_verification:records,financial_reconciliation:finance,failure:null,elapsed_seconds:0.16,
  execution_blockers:['Separate human approval is required.','Execution is not available.'],expires_at_utc:expires,execution_available:false}
const blocked = {...preflight,status:'blocked',destination_table_counts:counts,destination_records:10000,
  destination_empty:false,approval_eligible:false,
  execution_blockers:['Isolated destination is not empty.',...preflight.execution_blockers]}
const approval = {...safe,mode:'isolated_execution_approval',destination,destination_identity:identity,
  artifact_sha256:candidate.artifact_sha256,review_sha256:candidate.review_sha256,plan_sha256:candidate.plan_sha256,
  proposal_sha256:candidate.proposal_sha256,evidence_sha256:candidate.evidence_sha256,
  status:'approved_execution_locked',approved:true,approved_by:'local_demo_user',approval_scope:'isolated_candidate_only',
  approval_storage:'server_process_memory',execution_available:false,approval_sha256:sha('3'),preflight_sha256:preflight.preflight_sha256,
  source_snapshot_sha256:preflight.source_snapshot_sha256,destination_sha256:preflight.destination_sha256,expires_at_utc:expires}
const committed = {...safe,mode:'isolated_transactional_execution',status:'committed',inserted_records:10000,source_records:10000,
  table_counts:counts,record_verification:records,financial_reconciliation:finance,destination_writes:10000,
  approval_sha256:approval.approval_sha256,preflight_sha256:preflight.preflight_sha256,source_snapshot_sha256:preflight.source_snapshot_sha256,
  destination_sha256:observation.destination_sha256,plan_sha256:candidate.plan_sha256,approved_by:'local_demo_user',
  postcommit_verification_pending:true,execution_available:false}
const verification = {...candidate,...observation,mode:'read_only_persisted_destination_verification',status:'destination_verified',
  verification_passed:true,source_records:10000,expected_table_counts:counts,source_snapshot_sha256:sha('2'),
  destination_snapshot_sha256:sha('4'),verification_sha256:sha('5'),record_verification:records,financial_reconciliation:finance,
  candidate_dry_run_passed:true,constraint_validation_passed:true,constraint_errors:[],verified_at_utc:now,execution_available:false}
const base = '/api/planning/execution'
const binding = {scenario:candidate.scenario,artifact_sha256:candidate.artifact_sha256,review_sha256:candidate.review_sha256,plan_sha256:candidate.plan_sha256,confirmed:true}
const approvalBinding = {...binding,preflight_sha256:preflight.preflight_sha256,source_snapshot_sha256:preflight.source_snapshot_sha256,destination_sha256:preflight.destination_sha256,confirm_destination:destination.database}
function mock(t, responses = []) {
  const calls=[]
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    calls.push({url,method:options.method,body:options.body ? JSON.parse(options.body):undefined})
    const next=responses.shift()
    assert.ok(next, 'Unexpected fetch')
    assert.equal(url,base+next.path)
    if(next.error) throw new Error('PRIVATE_SENTINEL')
    return new Response(next.raw??JSON.stringify(next.value),{status:next.status??200})
  })
  return calls
}
const response=(path,value)=>({path,value})
const mutate=(value,change)=>{const d=structuredClone(value);change(d);return d}

test('destination and status are GET only; persisted rows are independent of process history',async t=>{
  const calls=mock(t,[response('/destination',observation),response('/status',status)])
  assert.equal((await fetchDestination()).destination_records,10000)
  assert.equal((await fetchExecutionStatus()).committed_records,0)
  assert.deepEqual(calls.map(x=>[x.method,x.body]),[['GET',undefined],['GET',undefined]])
})
test('invalid isolated destination labels and unsafe observation scope fail closed',()=>{
  for (const patch of [{port:15433},{database:'modern_parking'},{user:'execution_owner'},{schema:'other'}])
    assert.throws(()=>checkDestination({...observation,destination:{...destination,...patch}}),/safety/)
  for (const patch of [{mode:'other'},{destination_empty:true},{destination_records:1},{destination_writes:1},{live_api_requests:1},{historical_commit_proven:true},{migration_execution_authorized:true}])
    assert.throws(()=>checkDestination({...observation,...patch}),/safety/)
})
test('contradictory status and wrong destination fail closed',async t=>{
  mock(t,[response('/status',{...status,execution_available:true}),response('/status',{...status,destination:{...destination,port:15433}})])
  await assert.rejects(fetchExecutionStatus(),/Invalid execution status/)
  await assert.rejects(fetchExecutionStatus(),/Invalid execution status/)
})
test('no consent or unsafe candidate sends no POST for preflight or verification',async t=>{
  const calls=mock(t)
  for (const value of [false,1,'true',undefined]) {
    await assert.rejects(freshExecutionPreflight(candidate,value),/confirmation/)
    await assert.rejects(verifyDestination(candidate,observation,value),/confirmation/)
  }
  await assert.rejects(verifyDestination({...candidate,approved:true},observation,true),/checks/)
  assert.equal(calls.length,0)
})
test('populated preflight can be inspected but cannot be approved',async t=>{
  const calls=mock(t,[response('/preflight',blocked)])
  const result=await freshExecutionPreflight(candidate,true)
  assert.equal(result.approval_eligible,false)
  assert.deepEqual(calls[0].body,binding)
  await assert.rejects(approveExecution(candidate,result,observation,true,'migrato_execution'),/eligible preflight/)
  assert.equal(calls.length,1)
})
test('forged passing preflight with inconsistent reconciliation rejected',async t=>{
  mock(t,[response('/preflight',mutate(preflight,d=>d.record_verification.table_results.citations.matched_records--))])
  await assert.rejects(freshExecutionPreflight(candidate,true),/Unexpected preflight/)
})
test('approval requires strict consent, phrase, freshness and empty enabled destination',async t=>{
  const calls=mock(t)
  for (const [p,d,c,phrase] of [
    [preflight,enabled,false,'migrato_execution'],
    [preflight,enabled,true,'wrong'],
    [{...preflight,expires_at_utc:'2000-01-01T00:00:00Z'},enabled,true,'migrato_execution'],
    [preflight,observation,true,'migrato_execution'],
    [preflight,{...enabled,execution_enabled:false},true,'migrato_execution'],
  ]) await assert.rejects(approveExecution(candidate,p,d,c,phrase))
  assert.equal(calls.length,0)
})
test('fresh destination and pending server state checked before exact approval POST',async t=>{
  const calls=mock(t,[response('/destination',enabled),response('/status',status),response('/approve',approval)])
  assert.deepEqual(await approveExecution(candidate,preflight,enabled,true,'migrato_execution'),approval)
  assert.deepEqual(calls.map(x=>x.method),['GET','GET','POST'])
  assert.deepEqual(calls.at(-1).body,approvalBinding)
})
test('changed destination or missing pending preflight prevents approval POST',async t=>{
  const calls=mock(t,[response('/destination',observation),response('/destination',enabled),response('/status',{...status,pending_preflight:false})])
  for(let i=0;i<2;i++) await assert.rejects(approveExecution(candidate,preflight,enabled,true,'migrato_execution'))
  assert.ok(calls.every(x=>x.method==='GET'))
})
test('execution requires exact consent, phrase, matching grant, expiry and empty target',async t=>{
  const calls=mock(t)
  for (const [a,d,c,phrase] of [
    [approval,enabled,false,'EXECUTE INTO migrato_execution'],
    [approval,enabled,true,'EXECUTE'],
    [{...approval,plan_sha256:sha('0')},enabled,true,'EXECUTE INTO migrato_execution'],
    [{...approval,expires_at_utc:'2000-01-01T00:00:00Z'},enabled,true,'EXECUTE INTO migrato_execution'],
    [approval,observation,true,'EXECUTE INTO migrato_execution'],
  ]) await assert.rejects(executeApproved(candidate,preflight,a,d,c,phrase))
  assert.equal(calls.length,0)
})
test('stale active approval detected before POST',async t=>{
  const calls=mock(t,[response('/destination',enabled),response('/status',status)])
  await assert.rejects(executeApproved(candidate,preflight,approval,enabled,true,'EXECUTE INTO migrato_execution'),/not active/)
  assert.ok(calls.every(x=>x.method==='GET'))
})
test('exact one-shot request and valid mocked commit receipt',async t=>{
  const calls=mock(t,[response('/destination',enabled),response('/status',active),response('/execute',committed)])
  const result=await executeApproved(candidate,preflight,approval,enabled,true,'EXECUTE INTO migrato_execution')
  assert.equal(result.inserted_records,10000)
  assert.deepEqual(calls.map(x=>x.method),['GET','GET','POST'])
  assert.deepEqual(calls.at(-1).body,{...approvalBinding,approval_sha256:approval.approval_sha256,confirm_execution:'EXECUTE INTO migrato_execution'})
})
test('ambiguous execute failure never retries or exposes raw content',async t=>{
  const calls=mock(t,[response('/destination',enabled),response('/status',active),{path:'/execute',error:true}])
  await assert.rejects(executeApproved(candidate,preflight,approval,enabled,true,'EXECUTE INTO migrato_execution'),e=>/No request was retried/.test(e.message)&&!e.message.includes('PRIVATE_SENTINEL'))
  assert.equal(calls.filter(c=>c.method==='POST').length,1)
})
test('invalid commit receipt never accepted or retried',async t=>{
  const calls=mock(t,[response('/destination',enabled),response('/status',active),response('/execute',mutate(committed,d=>d.financial_reconciliation.invalid_payments=1))])
  await assert.rejects(executeApproved(candidate,preflight,approval,enabled,true,'EXECUTE INTO migrato_execution'),/Commit response/)
  assert.equal(calls.filter(c=>c.method==='POST').length,1)
})
test('verification is one explicit read-only POST with exact archive and observed identity',async t=>{
  const calls=mock(t,[response('/verify',verification)])
  const r=await verifyDestination(candidate,observation,true)
  assert.equal(r.record_verification.matched_fields,63000)
  assert.equal(r.destination_writes,0)
  assert.deepEqual(calls,[{url:base+'/verify',method:'POST',body:{...binding,destination_sha256:observation.destination_sha256}}])
})
test('malformed, unsafe, or contradictory verification reports fail closed',async t=>{
  const patches=[
    d=>d.review_sha256=sha('0'),d=>d.destination_sha256=sha('0'),d=>d.destination_writes=1,
    d=>d.migration_execution_authorized=true,d=>delete d.record_verification.table_results.citations.actual_records,
    d=>d.record_verification.table_results.citations.matched_records--,
    d=>{d.record_verification.expected_fields=0;d.record_verification.matched_fields=0},d=>d.financial_reconciliation.candidate_totals_cents.assessed++,
    d=>d.financial_reconciliation.invalid_payments=1,d=>d.constraint_errors=['bad constraint'],
    d=>{d.verification_passed=false;d.status='verification_failed'},
  ]
  const calls=mock(t,patches.map(p=>response('/verify',mutate(verification,p))))
  for(let i=0;i<patches.length;i++) await assert.rejects(verifyDestination(candidate,observation,true),undefined,'Invalid response case ' + i)
  assert.equal(calls.length,patches.length)
})
test('honest failed reconciliation is displayed as a failure',async t=>{
  const failed=mutate(verification,d=>{
    d.verification_passed=false;d.status='verification_failed';d.record_verification.passed=false
    d.record_verification.matched_records--;d.record_verification.matched_fields--;d.record_verification.error_count=1
    d.record_verification.errors={'citations.citation_status: mismatch':1};d.record_verification.table_results.citations.matched_records--
  })
  mock(t,[response('/verify',failed)])
  assert.equal((await verifyDestination(candidate,observation,true)).verification_passed,false)
})
test('verification HTTP error never leaks raw content or retries',async t=>{
  const calls=mock(t,[{path:'/verify',status:409,value:{detail:'PRIVATE_SENTINEL'}}])
  await assert.rejects(verifyDestination(candidate,observation,true),e=>!e.message.includes('PRIVATE_SENTINEL')&&/Refresh/.test(e.message))
  assert.equal(calls.length,1)
})
test('download preserves original server evidence bytes',async t=>{
  const raw=JSON.stringify(verification,null,4)+'\n'
  mock(t,[{path:'/verify',raw}])
  const result=await verifyDestination(candidate,observation,true)
  let captured
  t.mock.method(URL,'createObjectURL',blob=>{captured=blob;return 'blob:test'})
  const anchor={click(){},remove(){}}
  globalThis.document={createElement:()=>anchor,body:{appendChild(){}}}
  globalThis.window={setTimeout(){}}
  try {
    downloadEvidence(result,'report.json')
    assert.equal(await captured.text(),raw)
    assert.equal(anchor.download,'report.json')
  } finally {
    delete globalThis.document
    delete globalThis.window
  }
})

test('concurrent observations are serialized until the response body finishes',async t=>{
  const calls=[]
  let release
  let started
  const firstStarted=new Promise(resolve=>{started=resolve})
  const gate=new Promise(resolve=>{release=resolve})
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    calls.push([url,options.method])
    if(calls.length===1) {
      started()
      return {ok:true,text:async()=>{await gate;return JSON.stringify(observation)}}
    }
    return new Response(JSON.stringify(status))
  })
  const first=fetchDestination()
  const second=fetchExecutionStatus()
  await firstStarted
  assert.deepEqual(calls,[[base+'/destination','GET']])
  release()
  assert.equal((await first).destination_records,10000)
  assert.equal((await second).active_approval,false)
  assert.deepEqual(calls,[[base+'/destination','GET'],[base+'/status','GET']])
})
test('remount skips cancelled queued observation before making any request',async t=>{
  const calls=mock(t,[response('/destination',observation)])
  const controller=new AbortController()
  const cancelled=assert.rejects(fetchDestination(controller.signal),/cancelled/)
  controller.abort()
  const next=fetchDestination()
  await cancelled
  assert.equal((await next).destination_records,10000)
  assert.equal(calls.length,1)
})
test('remount drains an already-started server read instead of overlapping it',async t=>{
  let start
  const started=new Promise(resolve=>{start=resolve})
  let finish
  const wait=new Promise(resolve=>{finish=resolve})
  const calls=[]
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    calls.push(url)
    assert.equal(options.method,'GET')
    assert.equal(options.signal,undefined)
    if(calls.length===1){start();await wait}
    return new Response(JSON.stringify(observation))
  })
  const previous=new AbortController()
  const cancelled=assert.rejects(fetchDestination(previous.signal),/cancelled/)
  await started
  previous.abort()
  const next=fetchDestination()
  await Promise.resolve()
  assert.equal(calls.length,1)
  finish()
  await cancelled
  assert.equal((await next).destination_records,10000)
  assert.equal(calls.length,2)
})
test('read conflict is not retried; deliberate refresh can proceed',async t=>{
  const calls=mock(t,[{path:'/destination',status:409,value:{detail:'PRIVATE_SENTINEL'}},response('/destination',observation)])
  await assert.rejects(fetchDestination(),e=>/inspection is busy/.test(e.message)&&!e.message.includes('PRIVATE_SENTINEL'))
  assert.equal(calls.length,1)
  assert.equal((await fetchDestination()).destination_records,10000)
  assert.equal(calls.length,2)
})
