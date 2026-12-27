import type { PreparedClarification } from './clarifications'
import type { StructuredDraft, StructuredSuggestion } from './recorded'

const ROOT = '/api/planning/ai/live'
export const LIVE_SCENARIO = 'parking_clean_v1'
export const LIVE_MODEL = 'gpt-5.4-mini-2026-03-17'
const digest = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)
const count = (value: unknown) => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const strings = (value: unknown) => Array.isArray(value) && value.every((item) => typeof item === 'string')

export interface LiveStatus {
  enabled: boolean
  provider_configured: boolean
  scenario: typeof LIVE_SCENARIO
  model: string
  synthetic_only: true
  request_limit: number
  requests_used: number
  requests_remaining: number
  max_output_tokens_per_request: number
  budget_scope: 'server_process'
  active_proposals: number
  proposal_storage: 'server_process_memory'
  migration_execution_authorized: false
}

interface FieldRef { table: string; column: string }
interface Coverage {
  expected_count: number
  covered_count: number
  missing: FieldRef[]
  duplicates: FieldRef[]
  unexpected: FieldRef[]
  explicit_abstentions: FieldRef[]
  unresolved_fields: FieldRef[]
  complete: boolean
  fully_resolved: boolean
}

export interface LiveReport extends StructuredDraft {
  mode: 'live_ai' | 'live_ai_revision'
  scenario: typeof LIVE_SCENARIO
  proposal_id: string
  status: 'review_required'
  approved: false
  migration_execution_authorized: false
  destination_writes: 0
  live_api_requests: 1
  candidate_plan: null
  model: string
  proposal_format: 'structured_v1'
  evidence_mode: 'financial' | 'human_assisted_revision'
  evidence_sha256: string
  clarification_sha256?: string
  revision_input_sha256?: string
  mapping_coverage: Coverage
  validation_errors?: string[]
  elapsed_seconds: number
  usage: { input_tokens: number; output_tokens: number; total_tokens: number } | null
}

async function request(path: string, body?: object): Promise<unknown> {
  const response = await fetch(ROOT + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { Accept: 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
    ...(body === undefined ? { cache: 'no-store' } : { body: JSON.stringify(body) }),
  })
  if (!response.ok) {
    const message: Record<number, string> = {
      403: 'Live planning is disabled.',
      404: 'The original proposal is unavailable.',
      409: 'This proposal cannot be revised again or is currently in use.',
      422: 'The server rejected the request or business clarifications.',
      429: 'The server request budget is exhausted.',
      503: 'Live planning was unavailable. An attempted provider call may have used budget.',
    }
    throw new Error(message[response.status] ?? `Live planning request failed (HTTP ${response.status}).`)
  }
  return response.json()
}

export async function fetchLiveStatus(): Promise<LiveStatus> {
  const result = await request('/status') as LiveStatus
  if (!result || result.scenario !== LIVE_SCENARIO || result.model !== LIVE_MODEL ||
      result.synthetic_only !== true || result.migration_execution_authorized !== false ||
      typeof result.enabled !== 'boolean' || typeof result.provider_configured !== 'boolean' ||
      result.budget_scope !== 'server_process' || result.proposal_storage !== 'server_process_memory' ||
      result.request_limit !== 2 || result.max_output_tokens_per_request !== 16000 ||
      !count(result.requests_used) || !count(result.requests_remaining) || !count(result.active_proposals) ||
      result.requests_used + result.requests_remaining !== result.request_limit) {
    throw new Error('Live planning status failed safety checks.')
  }
  return result
}

export function liveBlockedReason(status: LiveStatus | null, stage: 'generate' | 'revise'): string | null {
  if (!status) return 'Check server status before sending a request.'
  if (!status.enabled) return 'Live AI is disabled on the server.'
  if (!status.provider_configured) return 'The AI provider is not configured.'
  if (status.requests_remaining === 0) return 'No requests remain in this server process.'
  if (stage === 'generate' && status.requests_remaining < 2) return 'Two requests are needed for a new initial-and-revision experiment.'
  if (stage === 'revise' && status.active_proposals === 0) return 'No server-retained proposal is available. The server may have restarted.'
  return null
}

const nullableString = (v: unknown) => v === null || typeof v === 'string'
const OPERATIONS = ['copy', 'split_name', 'normalize_plate', 'dollars_to_cents', 'stable_uuid', 'enum_map', 'outstanding_cents', 'unknown']

function validSuggestion(s: StructuredSuggestion): boolean {
  return !!s && nullableString(s.source_table) && typeof s.target_table === 'string' &&
    typeof s.target_column === 'string' && OPERATIONS.includes(s.operation) &&
    Array.isArray(s.inputs) && s.inputs.every((i) => !!i && (i.kind === 'column' || i.kind === 'sum') &&
      [i.column, i.table, i.value_column, i.foreign_key, i.local_key].every(nullableString)) &&
    (s.part === null || s.part === 'first' || s.part === 'last') && nullableString(s.namespace) &&
    (s.enum_entries === null || (Array.isArray(s.enum_entries) && s.enum_entries.every((e) =>
      !!e && typeof e.source_value === 'string' && typeof e.target_value === 'string'))) &&
    typeof s.explanation === 'string' && typeof s.needs_review === 'boolean' &&
    typeof s.confidence === 'number' && s.confidence >= 0 && s.confidence <= 1
}

function validCoverage(c: Coverage): boolean {
  return !!c && count(c.expected_count) && count(c.covered_count) && c.covered_count <= c.expected_count &&
    typeof c.complete === 'boolean' && typeof c.fully_resolved === 'boolean' &&
    [c.missing, c.duplicates, c.unexpected, c.explicit_abstentions, c.unresolved_fields].every((items) =>
      Array.isArray(items) && items.every((item) => !!item && typeof item.table === 'string' && typeof item.column === 'string'))
}

function validateReport(value: unknown, mode: LiveReport['mode']): LiveReport {
  const r = value as LiveReport
  if (!r || r.mode !== mode || r.scenario !== LIVE_SCENARIO ||
      typeof r.proposal_id !== 'string' || !/^[A-Za-z0-9_-]{32}$/.test(r.proposal_id) ||
      r.status !== 'review_required' || r.approved !== false || r.candidate_plan !== null ||
      r.migration_execution_authorized !== false || r.destination_writes !== 0 || r.live_api_requests !== 1 ||
      r.model !== LIVE_MODEL || r.proposal_format !== 'structured_v1' || !digest(r.evidence_sha256) ||
      r.evidence_mode !== (mode === 'live_ai' ? 'financial' : 'human_assisted_revision') ||
      !validCoverage(r.mapping_coverage) || !Array.isArray(r.suggestions) || !r.suggestions.every(validSuggestion) ||
      !strings(r.questions) || !strings(r.assumptions) ||
      (mode === 'live_ai' ? !strings(r.validation_errors) : !digest(r.clarification_sha256) || !digest(r.revision_input_sha256)) ||
      (r.validation_errors !== undefined && !strings(r.validation_errors)) ||
      typeof r.elapsed_seconds !== 'number' || !Number.isFinite(r.elapsed_seconds) || r.elapsed_seconds < 0 ||
      (r.usage !== null && (!r.usage || ![r.usage.input_tokens, r.usage.output_tokens, r.usage.total_tokens].every(count)))) {
    throw new Error('Live proposal failed response safety checks.')
  }
  return r
}

export async function generateLiveProposal(confirmed: boolean): Promise<LiveReport> {
  if (confirmed !== true) throw new Error('Explicit request confirmation required.')
  return validateReport(await request('/generate', { scenario: LIVE_SCENARIO, confirmed: true }), 'live_ai')
}

export async function reviseLiveProposal(original: LiveReport, clarifications: PreparedClarification, confirmed: boolean): Promise<LiveReport> {
  if (confirmed !== true) throw new Error('Explicit revision confirmation required.')
  validateReport(original, 'live_ai')
  if (clarifications.scenario !== LIVE_SCENARIO || clarifications.status !== 'approved' ||
      clarifications.approval?.scope !== 'business_clarifications_only' ||
      clarifications.approval?.migration_execution_authorized !== false ||
      !digest(clarifications.approval_sha256) || clarifications.rules?.length !== 8) {
    throw new Error('Prepare confirmed business clarifications first.')
  }
  const result = validateReport(await request('/revise', {
    scenario: LIVE_SCENARIO, confirmed: true, proposal_id: original.proposal_id, clarifications,
  }), 'live_ai_revision')
  if (result.proposal_id !== original.proposal_id || result.evidence_sha256 !== original.evidence_sha256 ||
      result.clarification_sha256 !== clarifications.approval_sha256) {
    throw new Error('Revision provenance does not match the original proposal and prepared requirements.')
  }
  return result
}

export function mappingSignature(s: StructuredSuggestion): string {
  return JSON.stringify([s.source_table, s.operation,
    s.inputs.map((i) => [i.kind, i.column, i.table, i.value_column, i.foreign_key, i.local_key]),
    s.part, s.namespace, s.enum_entries?.map((e) => JSON.stringify([e.source_value, e.target_value])).sort() ?? null])
}

export function compareMappings(initial: LiveReport, revised: LiveReport) {
  const groups = new Map<string, { table: string; column: string; initial: StructuredSuggestion[]; revised: StructuredSuggestion[] }>()
  for (const [stage, report] of [['initial', initial], ['revised', revised]] as const) {
    for (const s of report.suggestions) {
      const key = JSON.stringify([s.target_table, s.target_column])
      const row = groups.get(key) ?? { table: s.target_table, column: s.target_column, initial: [], revised: [] }
      row[stage].push(s)
      groups.set(key, row)
    }
  }
  return Array.from(groups.values(), (row) => ({
    ...row,
    changed: JSON.stringify(row.initial.map(mappingSignature).sort()) !== JSON.stringify(row.revised.map(mappingSignature).sort()),
    reviewChanged: JSON.stringify(row.initial.map((s) => s.needs_review).sort()) !== JSON.stringify(row.revised.map((s) => s.needs_review).sort()),
  })).sort((a, b) => a.table.localeCompare(b.table) || a.column.localeCompare(b.column))
}
