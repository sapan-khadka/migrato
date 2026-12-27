import type { StructuredDraft, StructuredSuggestion, ProposedInput } from './recorded'

export type ReviewSource = 'local_live_revised' | 'recorded_revised'
export type Operation = Exclude<StructuredSuggestion['operation'], 'unknown'>
export const SCENARIO = 'parking_clean_v1'
export const OPERATIONS: Operation[] = ['copy', 'normalize_plate', 'split_name', 'dollars_to_cents', 'stable_uuid', 'enum_map', 'outstanding_cents']
const ROOT = '/api/planning/review'
const isDigest = (v: unknown) => typeof v === 'string' && /^[a-f0-9]{64}$/.test(v)
const nonempty = (v: unknown): v is string => typeof v === 'string' && !!v.trim()
const nullable = (v: unknown) => v === null || typeof v === 'string'
const note = (v: unknown) => nonempty(v) && v.trim().length <= 1500
const strings = (v: unknown) => Array.isArray(v) && v.every(s => typeof s === 'string')
type Scope = { synthetic: true; approved: false; migration_execution_authorized: false; live_api_requests: 0; destination_writes: 0 }

export interface ReviewSnapshot extends Scope {
  source: ReviewSource
  scenario: typeof SCENARIO
  mode: 'human_mapping_review'
  model: string
  evidence_sha256: string
  clarification_sha256: string
  original_artifact_sha256: string
  proposal_sha256: string
  proposal: StructuredDraft
  supported_operations: Record<Operation, string>
}

export interface Correction { replacement: StructuredSuggestion; reason: string }
export interface Answer { index: number; answer: string }
export interface ReviewRequest {
  scenario: typeof SCENARIO
  proposal_sha256: string
  confirmed: true
  corrections: Correction[]
  question_answers: Answer[]
}

interface PlanField {
  target_column: string
  operation: Operation
  inputs: ({kind: 'column'; column: string} | {kind: 'sum'; table: string; value_column: string; foreign_key: string; local_key: string})[]
  part: 'first' | 'last' | null
  namespace: string | null
  mapping: Record<string, string> | null
}
interface PlanTable { source_table: string; target_table: string; fields: PlanField[] }
export interface CompiledReview extends Scope {
  source: ReviewSource
  scenario: typeof SCENARIO
  mode: 'human_review_compilation'
  status: 'compiled_unapproved'
  proposal_sha256: string
  evidence_sha256: string
  clarification_sha256: string
  confirmed_by: string
  confirmation_scope: 'mapping_review_only'
  changes: { target_table: string; target_column: string; original_operation: string; replacement_operation: string; reason: string }[]
  question_answers: (Answer & {question: string})[]
  reviewed_draft: StructuredDraft
  candidate_plan: {version: '1.0'; planner: 'ai'; tables: PlanTable[]}
  plan_sha256: string
  review_sha256: string
  schema_validation_passed: true
  dry_run_performed: false
}

export const fieldKey = (s: Pick<StructuredSuggestion, 'target_table' | 'target_column'>) => JSON.stringify([s.target_table,s.target_column])
export const needsCorrection = (s: StructuredSuggestion) => s.needs_review || s.operation === 'unknown'
export const columnInput = (column: string | null = null): ProposedInput => ({kind:'column', column, table:null, value_column:null, foreign_key:null, local_key:null})
export const sumInput = (): ProposedInput => ({kind:'sum', column:null, table:null, value_column:null, foreign_key:null, local_key:null})

const validSource = (s: unknown) => s === 'local_live_revised' || s === 'recorded_revised'
function safeScope(s: Scope) {
  return s && s.synthetic === true && s.approved === false && s.migration_execution_authorized === false &&
    s.live_api_requests === 0 && s.destination_writes === 0
}
function validSuggestion(s: StructuredSuggestion): boolean {
  return !!s && nullable(s.source_table) && nonempty(s.target_table) && nonempty(s.target_column) &&
    (s.operation === 'unknown' || OPERATIONS.includes(s.operation)) &&
    Array.isArray(s.inputs) && s.inputs.length <= 3 && s.inputs.every(i => !!i &&
      (i.kind === 'column' || i.kind === 'sum') && [i.column,i.table,i.value_column,i.foreign_key,i.local_key].every(nullable)) &&
    (s.part === null || s.part === 'first' || s.part === 'last') && nullable(s.namespace) &&
    (s.enum_entries === null || (Array.isArray(s.enum_entries) && s.enum_entries.every(e =>
      !!e && typeof e.source_value === 'string' && typeof e.target_value === 'string'))) &&
    typeof s.explanation === 'string' && typeof s.needs_review === 'boolean' &&
    Number.isFinite(s.confidence) && s.confidence >= 0 && s.confidence <= 1
}
function validDraft(d: StructuredDraft) {
  return !!d && Array.isArray(d.suggestions) && d.suggestions.length === 30 &&
    d.suggestions.every(validSuggestion) && new Set(d.suggestions.map(fieldKey)).size === 30 &&
    strings(d.questions) && d.questions.length <= 50 && strings(d.assumptions) && d.assumptions.length <= 50
}
export function checkSnapshot(value: unknown, source: ReviewSource): ReviewSnapshot {
  const d = value as ReviewSnapshot
  if (!validSource(source) || !safeScope(d) || d.source !== source || d.mode !== 'human_mapping_review' ||
      d.scenario !== SCENARIO || !nonempty(d.model) ||
      ![d.proposal_sha256,d.evidence_sha256,d.clarification_sha256,d.original_artifact_sha256].every(isDigest) ||
      !validDraft(d.proposal) || !d.supported_operations ||
      Object.keys(d.supported_operations).length !== OPERATIONS.length ||
      !OPERATIONS.every(op => nonempty(d.supported_operations[op]))) {
    throw new Error('Archived proposal failed response safety checks.')
  }
  return d
}
async function request(path: string, body?: ReviewRequest, signal?: AbortSignal): Promise<unknown> {
  const res = await fetch(ROOT + path, {
    method: body ? 'POST' : 'GET',
    cache: 'no-store', signal,
    headers: {Accept:'application/json', ...(body ? {'Content-Type':'application/json'} : {})},
    ...(body ? {body:JSON.stringify(body)} : {}),
  })
  if (!res.ok) {
    const messages: Record<number,string> = {
      404:'Review API not found. Restart the updated backend.',
      409:'Proposal or database evidence changed. Reload and review again; do not reuse this confirmation.',
      422:'Review or deterministic compilation rejected. Check field inputs, parameters, relationships and answers.',
      503:body ? 'Review validation unavailable. Check the local database connections.' : 'Selected archive unavailable or invalid. Select the bundled recorded proposal if the local archive is missing.',
    }
    throw new Error(messages[res.status] ?? `Review request failed (HTTP ${res.status}).`)
  }
  try { return await res.json() } catch { throw new Error('Review API returned an invalid JSON response.') }
}
export async function fetchReview(source: ReviewSource, signal?: AbortSignal) {
  if (!validSource(source)) throw new Error('Unsupported proposal source.')
  return checkSnapshot(await request('/'+source, undefined, signal),source)
}

export function changeOperation(s: StructuredSuggestion, operation: Operation): StructuredSuggestion {
  const first = s.inputs[0]?.kind === 'column' ? s.inputs[0].column : null
  return {...s, operation,
    inputs:operation === 'outstanding_cents' ?
      [columnInput(first), columnInput(s.inputs[1]?.kind === 'column' ? s.inputs[1].column : null),
        s.inputs[2]?.kind === 'sum' ? {...s.inputs[2]} : sumInput()] : [columnInput(first)],
    part:operation === 'split_name' ? s.part : null,
    namespace:operation === 'stable_uuid' ? s.namespace : null,
    enum_entries:operation === 'enum_map' ? s.enum_entries ?? [] : null,
  }
}

function validReplacement(s: StructuredSuggestion): boolean {
  if (!validSuggestion(s) || s.needs_review || s.operation === 'unknown' || !nonempty(s.source_table)) return false
  const column = (i: ProposedInput) => i.kind === 'column' && nonempty(i.column) &&
    (i.table === null || i.table === s.source_table) && i.value_column === null && i.foreign_key === null && i.local_key === null
  if (s.operation === 'outstanding_cents') {
    if (s.inputs.length !== 3 || !column(s.inputs[0]) || !column(s.inputs[1])) return false
    const i = s.inputs[2]
    if (i.kind !== 'sum' || i.column !== null || ![i.table,i.value_column,i.foreign_key,i.local_key].every(nonempty)) return false
  } else if (s.inputs.length !== 1 || !column(s.inputs[0])) return false
  if (s.operation === 'split_name' ? s.part === null : s.part !== null) return false
  if (s.operation === 'stable_uuid' ? !nonempty(s.namespace) : s.namespace !== null) return false
  if (s.operation === 'enum_map') {
    if (!s.enum_entries?.length || new Set(s.enum_entries.map(e=>e.source_value)).size !== s.enum_entries.length) return false
  } else if (s.enum_entries !== null) return false
  return true
}
export function reviewBlocker(snapshot: ReviewSnapshot, corrections: Correction[], answers: Answer[]): string | null {
  const originals = new Map(snapshot.proposal.suggestions.map(s=>[fieldKey(s),s]))
  const seen = new Set<string>()
  for (const c of corrections) {
    const key = fieldKey(c.replacement)
    if (!originals.has(key) || seen.has(key)) return 'Invalid or duplicate correction.'
    seen.add(key)
    if (!note(c.reason) || !validReplacement(c.replacement)) return 'Complete every correction and its review reason.'
  }
  if (snapshot.proposal.suggestions.some(s=>needsCorrection(s) && !seen.has(fieldKey(s)))) return 'Resolve every flagged or unknown mapping.'
  const answered = new Set(answers.map(a=>a.index))
  if (answers.length !== snapshot.proposal.questions.length || answered.size !== answers.length ||
      answers.some(a=>!Number.isInteger(a.index) || a.index<0 || a.index>=snapshot.proposal.questions.length || !note(a.answer))) return 'Answer every outstanding question.'
  return null
}
function signature(s: StructuredSuggestion) {
  return JSON.stringify([s.source_table,s.operation,s.inputs.map(i=>i.kind==='column'?['column',i.column]:['sum',i.table,i.value_column,i.foreign_key,i.local_key]),s.part,s.namespace,
    s.enum_entries?.map(e=>JSON.stringify([e.source_value,e.target_value])).sort()??null])
}
function verifyCompiled(value: unknown, snapshot: ReviewSnapshot, corrections: Correction[], answers: Answer[]): CompiledReview {
  const r = value as CompiledReview
  const fail = () => { throw new Error('Compiled response failed safety or provenance checks.') }
  if (!safeScope(r) || r.mode !== 'human_review_compilation' || r.status !== 'compiled_unapproved' ||
      r.scenario !== SCENARIO || r.source !== snapshot.source || r.proposal_sha256 !== snapshot.proposal_sha256 ||
      r.evidence_sha256 !== snapshot.evidence_sha256 || r.clarification_sha256 !== snapshot.clarification_sha256 ||
      r.confirmation_scope !== 'mapping_review_only' || r.confirmed_by !== 'local_demo_user' ||
      r.schema_validation_passed !== true || r.dry_run_performed !== false ||
      ![r.plan_sha256,r.review_sha256].every(isDigest) ||
      !validDraft(r.reviewed_draft) || r.reviewed_draft.questions.length !== 0 ||
      r.reviewed_draft.suggestions.some(needsCorrection) ||
      JSON.stringify(r.reviewed_draft.assumptions) !== JSON.stringify(snapshot.proposal.assumptions) ||
      !Array.isArray(r.changes) || r.changes.length !== corrections.length ||
      !Array.isArray(r.question_answers) || r.question_answers.length !== answers.length ||
      r.candidate_plan?.version !== '1.0' || r.candidate_plan.planner !== 'ai' || !Array.isArray(r.candidate_plan.tables)) fail()
  const originals = new Map(snapshot.proposal.suggestions.map(s=>[fieldKey(s),s]))
  const edited = new Map(corrections.map(c=>[fieldKey(c.replacement),c]))
  for (const s of r.reviewed_draft.suggestions) {
    const original = originals.get(fieldKey(s))
    const correction = edited.get(fieldKey(s))
    if (!original || signature(s) !== signature(correction?.replacement ?? original) ||
      s.confidence !== original.confidence ||
      s.explanation !== (correction ? 'Human review: '+correction.reason.trim() : original.explanation)) fail()
  }
  for (const c of corrections) {
    const matches = r.changes.filter(x=>x && fieldKey(x)===fieldKey(c.replacement))
    if (matches.length !== 1 || matches[0].reason !== c.reason.trim() ||
      matches[0].replacement_operation !== c.replacement.operation ||
      matches[0].original_operation !== originals.get(fieldKey(c.replacement))?.operation) fail()
  }
  for (const a of answers) {
    const matches = r.question_answers.filter(x=>x && x.index===a.index)
    if (matches.length!==1 || matches[0].answer!==a.answer.trim() || matches[0].question!==snapshot.proposal.questions[a.index]) fail()
  }
  const reviewed = new Map(r.reviewed_draft.suggestions.map(s=>[fieldKey(s),s]))
  const seen = new Set<string>(), tables = new Set<string>()
  for (const t of r.candidate_plan.tables) {
    if (!t || !nonempty(t.target_table) || !nonempty(t.source_table) || tables.has(t.target_table) || !Array.isArray(t.fields) || !t.fields.length) fail()
    tables.add(t.target_table)
    for (const f of t.fields) {
      if (!f || !Array.isArray(f.inputs)) fail()
      const key = fieldKey({target_table:t.target_table,target_column:f.target_column})
      const expected = reviewed.get(key)
      if (!expected || seen.has(key) || f.operation !== expected.operation || t.source_table !== expected.source_table ||
          f.part !== expected.part || f.namespace !== expected.namespace ||
          JSON.stringify(f.inputs.map(i=>i.kind==='column'?['column',i.column]:['sum',i.table,i.value_column,i.foreign_key,i.local_key])) !==
          JSON.stringify(expected.inputs.map(i=>i.kind==='column'?['column',i.column]:['sum',i.table,i.value_column,i.foreign_key,i.local_key])) ||
          JSON.stringify(f.mapping === null ? null : Object.entries(f.mapping).map(e=>JSON.stringify(e)).sort()) !==
          JSON.stringify(expected.enum_entries?.map(e=>JSON.stringify([e.source_value,e.target_value])).sort()??null)) fail()
      seen.add(key)
    }
  }
  if (seen.size !== 30) fail()
  return r
}
export async function compileReview(snapshot: ReviewSnapshot, corrections: Correction[], answers: Answer[], confirmed: boolean) {
  checkSnapshot(snapshot,snapshot.source)
  if (confirmed !== true) throw new Error('Explicit mapping review confirmation required.')
  const blocker = reviewBlocker(snapshot,corrections,answers)
  if (blocker) throw new Error(blocker)
  const body: ReviewRequest = {scenario:SCENARIO,proposal_sha256:snapshot.proposal_sha256,confirmed:true,
    corrections:corrections.map(c=>({replacement:c.replacement,reason:c.reason.trim()})),
    question_answers:answers.map(a=>({index:a.index,answer:a.answer.trim()}))}
  const response = await request('/'+snapshot.source+'/validate',body)
  try { return verifyCompiled(response,snapshot,body.corrections,body.question_answers) }
  catch { throw new Error('Compiled response failed safety or provenance checks.') }
}
