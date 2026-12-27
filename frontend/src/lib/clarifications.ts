/** M3.3A: typed, local-only business-rule preparation. No model or migration calls. */
export interface TemplateRule {
  id: string
  category: string
  sample_requirement: string
}

export interface ClarificationTemplate {
  scenario: 'parking_clean_v1'
  mode: 'sample_requirements'
  synthetic: true
  rules: TemplateRule[]
  migration_execution_authorized: false
}

export interface EditableRule {
  id: string
  requirement: string
}

export interface PreparedClarification {
  version: '1.0'
  scenario: 'parking_clean_v1'
  evidence_type: 'human_business_clarifications'
  status: 'approved'
  rules: Array<{ id: string; category: string; requirement: string }>
  approval: {
    approved_by: string
    approved_at_utc: string
    scope: 'business_clarifications_only'
    migration_execution_authorized: false
  }
  approval_sha256: string
}

export interface PreparedResponse {
  mode: 'local_clarification_preparation'
  status: 'prepared'
  synthetic: true
  live_api_requests: 0
  destination_writes: 0
  migration_execution_authorized: false
  clarifications: PreparedClarification
}

const ROOT = '/api/planning/clarifications'
const ids = Array.from({ length: 8 }, (_, index) => `BR-${String(index + 1).padStart(3, '0')}`)

export async function loadClarificationTemplate(signal?: AbortSignal): Promise<ClarificationTemplate> {
  const response = await fetch(`${ROOT}/template`, {
    signal,
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new Error(`Clarification template unavailable (${response.status})`)
  const result = await response.json() as ClarificationTemplate
  if (
    result.scenario !== 'parking_clean_v1' ||
    result.mode !== 'sample_requirements' ||
    result.synthetic !== true ||
    result.migration_execution_authorized !== false ||
    !Array.isArray(result.rules) ||
    result.rules.length !== 8 ||
    ids.some((id, index) => result.rules[index]?.id !== id ||
      typeof result.rules[index]?.sample_requirement !== 'string')
  ) {
    throw new Error('Unexpected clarification template response')
  }
  return result
}

export async function prepareClarifications(rules: EditableRule[]): Promise<PreparedResponse>
export async function prepareClarifications(rules: EditableRule | EditableRule[]): Promise<PreparedResponse> {
  if (!Array.isArray(rules) || rules.length !== 8 ||
      rules.some((rule, index) => rule.id !== ids[index] ||
        !rule.requirement.trim() || rule.requirement.trim().length > 1500)) {
    throw new Error('Eight nonempty, ordered business requirements are required')
  }
  const response = await fetch(`${ROOT}/prepare`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ scenario: 'parking_clean_v1', confirmed: true, rules }),
  })
  if (!response.ok) throw new Error(`Clarification preparation failed (${response.status})`)
  const result = await response.json() as PreparedResponse
  if (
    result.mode !== 'local_clarification_preparation' ||
    result.status !== 'prepared' ||
    result.synthetic !== true ||
    result.live_api_requests !== 0 ||
    result.destination_writes !== 0 ||
    result.migration_execution_authorized !== false ||
    result.clarifications?.approval?.scope !== 'business_clarifications_only' ||
    result.clarifications?.approval?.migration_execution_authorized !== false ||
    result.clarifications?.rules?.length !== 8 ||
    !/^[a-f0-9]{64}$/.test(result.clarifications.approval_sha256)
  ) {
    throw new Error('Clarification response failed safety checks')
  }
  return result
}
