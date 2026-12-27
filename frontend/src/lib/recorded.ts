/** Typed, review-only access to synthetic recorded AI experiments. */

export type RecordedStage = 'initial' | 'revised'

export interface ProposedInput {
  kind: 'column' | 'sum'
  column: string | null
  table: string | null
  value_column: string | null
  foreign_key: string | null
  local_key: string | null
}

export interface StructuredSuggestion {
  source_table: string | null
  target_table: string
  target_column: string
  operation: 'copy' | 'split_name' | 'normalize_plate' | 'dollars_to_cents' | 'stable_uuid' | 'enum_map' | 'outstanding_cents' | 'unknown'
  inputs: ProposedInput[]
  part: 'first' | 'last' | null
  namespace: string | null
  enum_entries: { source_value: string; target_value: string }[] | null
  explanation: string
  needs_review: boolean
  confidence: number
}

export interface StructuredDraft {
  suggestions: StructuredSuggestion[]
  questions: string[]
  assumptions: string[]
}

export interface FieldEvaluation {
  target_table: string
  target_column: string
  covered: boolean
  operation_correct: boolean
  inputs_correct: boolean
  parameters_correct: boolean
  fully_correct: boolean
  needs_review: boolean | null
}

export interface RecordedProposal {
  scenario: 'parking_clean_v1'
  stage: RecordedStage
  mode: 'recorded_experiment'
  synthetic: true
  model: string
  status: 'review_required'
  approved: false
  migration_execution_authorized: false
  live_api_requests: 0
  destination_writes: 0
  provenance: {
    original_artifact: string
    original_sha256: string
    evidence_sha256: string
    clarification_sha256: string | null
  }
  recorded_usage: { input_tokens: number; output_tokens: number; total_tokens: number }
  recorded_elapsed_seconds: number
  proposal: StructuredDraft
  evaluation: {
    expected_fields: number
    covered_fields: number
    operation_correct_fields: number
    input_correct_fields: number
    parameter_correct_fields: number
    fully_correct_fields: number
    fully_correct_percent: number
    fully_correct_without_review: number
    unexpected_fields: string[][]
    field_results: FieldEvaluation[]
  }
}

export async function fetchRecordedProposal(stage: RecordedStage, signal?: AbortSignal): Promise<RecordedProposal> {
  const response = await fetch(`/api/planning/ai/recorded/${stage}`, {
    signal,
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new Error(`Recorded AI evidence unavailable (${response.status})`)
  const data: RecordedProposal = await response.json()
  if (
    data.stage !== stage || data.mode !== 'recorded_experiment' ||
    data.synthetic !== true || data.approved !== false ||
    data.migration_execution_authorized !== false || data.live_api_requests !== 0 ||
    data.destination_writes !== 0 || !Array.isArray(data.proposal?.suggestions)
  ) {
    throw new Error('Recorded AI evidence failed safety checks')
  }
  return data
}
