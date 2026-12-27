import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  fetchLiveStatus, generateLiveProposal, reviseLiveProposal, compareMappings,
  liveBlockedReason, LIVE_MODEL, LIVE_SCENARIO,
} from '../src/lib/live.ts'

const sha = 'a'.repeat(64)
const digest = 'b'.repeat(64)
const id = 'A'.repeat(32)
const status = {
  enabled: true, provider_configured: true, scenario: LIVE_SCENARIO, model: LIVE_MODEL,
  synthetic_only: true, request_limit: 2, requests_used: 0, requests_remaining: 2,
  max_output_tokens_per_request: 16000, budget_scope: 'server_process',
  active_proposals: 0, proposal_storage: 'server_process_memory', migration_execution_authorized: false,
}
const suggestion = {
  source_table: 'tbl_prk_person', target_table: 'account_holders', target_column: 'first_name',
  operation: 'split_name', inputs: [{kind:'column', column:'nm_full', table:null, value_column:null, foreign_key:null, local_key:null}],
  part: 'first', namespace: null, enum_entries: null, explanation: 'Example only', needs_review: true, confidence: 0.7,
}
const original = {
  mode:'live_ai', scenario: LIVE_SCENARIO, proposal_id:id, status:'review_required',
  approved:false, migration_execution_authorized:false, destination_writes:0, live_api_requests:1,
  candidate_plan:null, model:LIVE_MODEL, proposal_format:'structured_v1', evidence_mode:'financial',
  evidence_sha256:sha, mapping_coverage:{expected_count:1,covered_count:1,missing:[],duplicates:[],unexpected:[],
    explicit_abstentions:[],unresolved_fields:[{table:'account_holders',column:'first_name'}],complete:true,fully_resolved:false},
  validation_errors:[], questions:[], assumptions:[], suggestions:[suggestion], elapsed_seconds:1, usage:null,
}
const clarifications = {
  scenario:LIVE_SCENARIO, version:'1.0', evidence_type:'human_business_clarifications', status:'approved',
  approval:{scope:'business_clarifications_only',migration_execution_authorized:false,approved_by:'demo',approved_at_utc:'2026-12-27T00:00:00Z'},
  approval_sha256:digest,
  rules:Array.from({length:8},(_,i)=>({id:`BR-00${i+1}`,category:'fictional',requirement:'Synthetic test only'})),
}
const revised = {
  ...original, mode:'live_ai_revision', evidence_mode:'human_assisted_revision', clarification_sha256:digest,
  revision_input_sha256:'c'.repeat(64), validation_errors:undefined,
  suggestions:[{...suggestion,needs_review:false}],
}
function mockFetch(t, result, code = 200) {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (path, init) => {
    calls.push({path, init})
    return new Response(JSON.stringify(result), {status:code,headers:{'Content-Type':'application/json'}})
  })
  return calls
}
test('status is GET only and disabled status blocks both paid stages', async (t) => {
  const calls=mockFetch(t,{...status,enabled:false})
  const result=await fetchLiveStatus()
  assert.equal(calls[0].path,'/api/planning/ai/live/status')
  assert.equal(calls[0].init.method,'GET')
  assert.ok(liveBlockedReason(result,'generate'))
  assert.ok(liveBlockedReason(result,'revise'))
})
test('status fail-closed on wrong scenario or unsafe execution scope', async t => {
  mockFetch(t,{...status,migration_execution_authorized:true})
  await assert.rejects(fetchLiveStatus(),/safety checks/)
})
test('two-call budget and proposal availability gate stages', () => {
  assert.equal(liveBlockedReason(status,'generate'),null)
  assert.ok(liveBlockedReason(status,'revise'))
  const after={...status,requests_used:1,requests_remaining:1,active_proposals:1}
  assert.ok(liveBlockedReason(after,'generate'))
  assert.equal(liveBlockedReason(after,'revise'),null)
  assert.ok(liveBlockedReason({...after,provider_configured:false},'revise'))
})
test('without consent neither action calls fetch', async t => {
  const calls=mockFetch(t,original)
  await assert.rejects(generateLiveProposal(false),/confirmation/)
  await assert.rejects(reviseLiveProposal(original,clarifications,false),/confirmation/)
  assert.equal(calls.length,0)
})
test('generation sends exactly one confirmed synthetic POST', async t => {
  const calls=mockFetch(t,original)
  assert.deepEqual(await generateLiveProposal(true),original)
  assert.equal(calls.length,1)
  assert.equal(calls[0].path,'/api/planning/ai/live/generate')
  assert.equal(calls[0].init.method,'POST')
  assert.deepEqual(JSON.parse(calls[0].init.body),{scenario:LIVE_SCENARIO,confirmed:true})
})
test('unsafe report rejected', async t => {
  mockFetch(t,{...original,approved:true})
  await assert.rejects(generateLiveProposal(true),/safety checks/)
})
test('revision binds exact proposal and clarification document', async t => {
  const calls=mockFetch(t,revised)
  const result=await reviseLiveProposal(original,clarifications,true)
  assert.equal(result.clarification_sha256,digest)
  assert.equal(result.validation_errors,undefined)
  assert.equal(calls.length,1)
  assert.equal(calls[0].path,'/api/planning/ai/live/revise')
  assert.deepEqual(JSON.parse(calls[0].init.body),{scenario:LIVE_SCENARIO,confirmed:true,proposal_id:id,clarifications})
})
test('revision rejects mismatched provenance', async t => {
  mockFetch(t,{...revised,clarification_sha256:sha})
  await assert.rejects(reviseLiveProposal(original,clarifications,true),/provenance/)
})
test('revision rejects authorization in document without a request', async t => {
  const calls=mockFetch(t,revised)
  await assert.rejects(reviseLiveProposal(original,{...clarifications,approval:{...clarifications.approval,migration_execution_authorized:true}},true))
  assert.equal(calls.length,0)
})
test('provider failure never retries automatically or echoes body', async t => {
  const calls=mockFetch(t,{detail:'PRIVATE_SENTINEL'},503)
  await assert.rejects(generateLiveProposal(true),e=>e.message.includes('budget')&&!e.message.includes('PRIVATE_SENTINEL'))
  assert.equal(calls.length,1)
})
test('review flags and parameter changes are distinct; duplicates retained', () => {
  const [flag]=compareMappings(original,revised)
  assert.equal(flag.changed,false)
  assert.equal(flag.reviewChanged,true)
  const [change]=compareMappings(original,{...revised,suggestions:[{...suggestion,part:'last'},suggestion]})
  assert.equal(change.changed,true)
  assert.equal(change.revised.length,2)
})
