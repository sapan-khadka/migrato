import type { Candidate } from './preflight.ts'
import { checkCandidate, validVerification, validFinance } from './preflight.ts'

export const EXECUTION_TABLES = ['account_holders', 'registered_vehicles', 'citations', 'parking_passes', 'transactions'] as const
export const MONEY_CATEGORIES = ['assessed', 'adjustments', 'payments', 'outstanding'] as const
type TableName = typeof EXECUTION_TABLES[number]
type MoneyCategory = typeof MONEY_CATEGORIES[number]
export type Counts = Record<TableName, number>
export type Money = Record<MoneyCategory, number>

export interface DestinationObservation {
  scenario: 'parking_clean_v1'
  synthetic: true
  status: 'populated_destination' | 'empty_destination'
  destination: { host: string; port: number; database: string; user: string; schema: string }
  destination_sha256: string
  destination_table_counts: Counts
  destination_records: number
  destination_empty: boolean
  historical_commit_proven: false
  execution_enabled: boolean
  observed_at_utc: string
  destination_writes: 0
  live_api_requests: 0
}

export interface ExecutionStatus {
  pending_preflight: boolean
  active_approval: boolean
  execution_available: boolean
  migration_execution_authorized: false
  execution_completed: boolean
  committed_records: number
  postcommit_verification_pending: boolean
  approval_storage: string
}

export interface ExecutionPreflight {
  scenario: 'parking_clean_v1'
  status: 'ready_for_approval' | 'blocked'
  preflight_sha256: string
  source_snapshot_sha256: string
  destination_sha256: string
  artifact_sha256: string
  review_sha256: string
  plan_sha256: string
  destination_records: number
  destination_empty: boolean
  destination_table_counts: Counts
  expected_table_counts: Counts
  source_records: number
  approval_eligible: boolean
  dry_run_passed: boolean
  execution_blockers: string[]
  expires_at_utc: string
  migration_execution_authorized: false
  destination_writes: 0
  live_api_requests: 0
}

export interface ExecutionApproval {
  status: 'approved_execution_locked'
  approved: true
  approved_by: 'local_demo_user'
  approval_scope: 'isolated_candidate_only'
  approval_sha256: string
  preflight_sha256: string
  artifact_sha256: string
  review_sha256: string
  plan_sha256: string
  source_snapshot_sha256: string
  destination_sha256: string
  expires_at_utc: string
  migration_execution_authorized: false
  execution_available: false
  destination_writes: 0
  live_api_requests: 0
}

export interface TableReconciliation {
  expected_records: number
  actual_records: number
  matched_records: number
  missing_records: number
  unexpected_records: number
}
export interface RecordReconciliation {
  passed: boolean
  expected_records: number
  actual_records: number
  matched_records: number
  expected_fields: number
  matched_fields: number
  error_count: number
  table_results: Record<TableName, TableReconciliation>
  errors: Record<string, number>
}
export interface FinancialReconciliation {
  passed: boolean
  expected_totals_cents: Money
  candidate_totals_cents: Money
  differences_cents: Money
  invalid_citations: number
  invalid_payments: number
  status_counts_match: boolean
}

export interface ExecutionCommit {
  status: 'committed'
  inserted_records: number
  source_records: number
  table_counts: Counts
  record_verification: RecordReconciliation
  financial_reconciliation: FinancialReconciliation
  approval_sha256: string
  preflight_sha256: string
  destination_writes: number
  live_api_requests: 0
  postcommit_verification_pending: true
  execution_available: false
}

export interface PersistedVerification {
  scenario: 'parking_clean_v1'
  status: 'destination_verified' | 'verification_failed'
  verification_passed: boolean
  historical_commit_proven: false
  destination_sha256: string
  destination_snapshot_sha256: string
  source_snapshot_sha256: string
  plan_sha256: string
  verification_sha256: string
  destination_records: number
  source_records: number
  expected_table_counts: Counts
  destination_table_counts: Counts
  record_verification: RecordReconciliation
  financial_reconciliation: FinancialReconciliation
  candidate_dry_run_passed: boolean
  constraint_validation_passed: boolean
  constraint_errors: string[]
  verified_at_utc: string
  destination_writes: 0
  live_api_requests: 0
  execution_available: false
}

const ROOT = '/api/planning/execution'
const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const isDigest = (value: unknown) => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value)
const isCount = (value: unknown): value is number => Number.isSafeInteger(value) && (value as number) >= 0
const isCounts = (value: unknown): value is Counts =>
  isObject(value) && EXECUTION_TABLES.every(name => isCount(value[name])) && Object.keys(value).length === EXECUTION_TABLES.length
const total = (counts: Counts) => EXECUTION_TABLES.reduce((n, name) => n + counts[name], 0)
const expectedFieldCount = (counts: Counts) => counts.account_holders * 6 +
  counts.registered_vehicles * 5 + counts.citations * 8 + counts.parking_passes * 6 + counts.transactions * 5
const sameCounts = (a: Counts, b: Counts) => EXECUTION_TABLES.every(name => a[name] === b[name])
const exactDestination = (value: unknown) => isObject(value) &&
  value.host === '127.0.0.1' && value.port === 15435 &&
  value.database === 'migrato_execution' && value.user === 'execution_writer' && value.schema === 'public'
const isDate = (value: unknown) => typeof value === 'string' && Number.isFinite(Date.parse(value))
const unexpired = (value: string) => isDate(value) && Date.parse(value) > Date.now()
const safeRead = (raw: Record<string, unknown>) => raw.scenario === 'parking_clean_v1' &&
  raw.synthetic === true && raw.migration_execution_authorized === false &&
  raw.destination_writes === 0 && raw.live_api_requests === 0
const matchesCandidate = (raw: Record<string, unknown>, candidate: Candidate) =>
  raw.artifact_sha256 === candidate.artifact_sha256 && raw.review_sha256 === candidate.review_sha256 &&
  raw.plan_sha256 === candidate.plan_sha256 && raw.proposal_sha256 === candidate.proposal_sha256 &&
  raw.evidence_sha256 === candidate.evidence_sha256
const rawEvidence = new WeakMap<object, string>()
function requireConfirmation(confirmed: boolean) {
  if (confirmed !== true) throw new Error('Explicit confirmation is required.')
}

async function request(path: string, body?: object): Promise<unknown> {
  let response: Response
  try {
    response = await fetch(ROOT + path, {
      method: body ? 'POST' : 'GET',
      cache: 'no-store',
      headers: { Accept: 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}),
    })
  } catch {
    throw new Error('Local execution API unavailable. No request was retried.')
  }
  if (!response.ok) {
    // Deliberately do not echo provider/DB error details or untrusted response content.
    const message: Record<number, string> = {
      403: 'Execution is disabled on the local backend. No migration was performed.',
      404: 'Execution endpoint unavailable. Restart the updated backend.',
      409: body ? 'The selected approval, snapshot, or destination changed. Refresh and begin a new preflight; never retry execution automatically.'
        : 'Destination inspection is busy or its evidence changed. Refresh state after the other operation completes.',
      422: 'The request was rejected. Review confirmations and snapshot constraints.',
      429: 'A migration-related operation is busy or rate limited.',
      503: 'Local database operation unavailable. Inspect destination before any further attempt.',
    }
    throw new Error(message[response.status] ?? `Execution API returned HTTP ${response.status}. No automatic retry.`)
  }
  try {
    const raw = await response.text()
    const value: unknown = JSON.parse(raw)
    if (isObject(value)) rawEvidence.set(value, raw)
    return value
  }
  catch { throw new Error('Invalid response from local execution API.') }
}

export function checkDestination(raw: unknown): DestinationObservation {
  if (!isObject(raw) || raw.scenario !== 'parking_clean_v1' || raw.synthetic !== true ||
      raw.migration_execution_authorized !== false || raw.destination_writes !== 0 || raw.live_api_requests !== 0 ||
      raw.historical_commit_proven !== false || raw.mode !== 'read_only_destination_observation' ||
      !exactDestination(raw.destination) || !exactDestination(raw.destination_identity) ||
      !isDigest(raw.destination_sha256) || !isCounts(raw.destination_table_counts) || !isCount(raw.destination_records) ||
      raw.destination_records !== total(raw.destination_table_counts) ||
      raw.destination_empty !== (raw.destination_records === 0) || typeof raw.execution_enabled !== 'boolean' ||
      raw.status !== (raw.destination_empty ? 'empty_destination' : 'populated_destination') ||
      !isDate(raw.observed_at_utc)) {
    throw new Error('Destination observation failed safety checks. No execution is permitted.')
  }
  return raw as unknown as DestinationObservation
}

// Both GET endpoints share the backend's process-local execution lock.
// React can mount, clean up and remount an effect before the first database
// read finishes. Aborting an HTTP client does not cancel that server work.
// Skip cancelled queued observations, and drain already-started reads before
// allowing the next observation to start. Never retry a failed request.
let inspectionTail: Promise<void> = Promise.resolve()
function inspect(path: '/destination' | '/status', signal?: AbortSignal): Promise<unknown> {
  const job = inspectionTail.then(async () => {
    if (signal?.aborted) throw new Error('Inspection cancelled.')
    const result = await request(path)
    if (signal?.aborted) throw new Error('Inspection cancelled.')
    return result
  })
  inspectionTail = job.then(() => undefined, () => undefined)
  return job
}

export async function fetchDestination(signal?: AbortSignal): Promise<DestinationObservation> {
  return checkDestination(await inspect('/destination', signal))
}
export async function fetchExecutionStatus(signal?: AbortSignal): Promise<ExecutionStatus> {
  const raw = await inspect('/status', signal)
  if (!isObject(raw) || raw.scenario !== 'parking_clean_v1' || !exactDestination(raw.destination) ||
      raw.live_api_requests !== 0 || raw.approval_storage !== 'server_process_memory' ||
      raw.migration_execution_authorized !== false || typeof raw.pending_preflight !== 'boolean' ||
      typeof raw.active_approval !== 'boolean' || typeof raw.execution_available !== 'boolean' ||
      typeof raw.execution_completed !== 'boolean' || !isCount(raw.committed_records) ||
      raw.postcommit_verification_pending !== raw.execution_completed ||
      raw.destination_writes !== raw.committed_records || raw.execution_completed !== (raw.committed_records > 0) ||
      (raw.execution_available === true && raw.active_approval !== true)) {
    throw new Error('Invalid execution status. No execution is permitted.')
  }
  return raw as unknown as ExecutionStatus
}

function requestCandidate(candidate: Candidate) {
  checkCandidate(candidate)
  return { scenario: candidate.scenario, artifact_sha256: candidate.artifact_sha256,
    review_sha256: candidate.review_sha256, plan_sha256: candidate.plan_sha256, confirmed: true }
}

export async function freshExecutionPreflight(candidate: Candidate, confirmed: boolean): Promise<ExecutionPreflight> {
  requireConfirmation(confirmed)
  const raw = await request('/preflight', requestCandidate(candidate))
  return checkExecutionPreflight(raw, candidate)
}
function checkExecutionPreflight(raw: unknown, candidate: Candidate): ExecutionPreflight {
  if (!isObject(raw) || !['ready_for_approval','blocked'].includes(String(raw.status)) ||
      !safeRead(raw) || raw.approved !== false || raw.execution_available !== false ||
      raw.mode !== 'isolated_execution_preparation' || raw.source !== candidate.source ||
      raw.candidate_tables !== candidate.candidate_tables || raw.candidate_fields !== candidate.candidate_fields || !exactDestination(raw.destination) ||
      !exactDestination(raw.destination_identity) || !matchesCandidate(raw, candidate) ||
      !isDigest(raw.preflight_sha256) || !isDigest(raw.source_snapshot_sha256) || !isDigest(raw.destination_sha256) ||
      !isCounts(raw.destination_table_counts) || !isCount(raw.destination_records) ||
      !isCount(raw.source_records) || !isCounts(raw.expected_table_counts) ||
      raw.source_records !== total(raw.expected_table_counts) || typeof raw.dry_run_passed !== 'boolean' ||
      typeof raw.approval_eligible !== 'boolean' || typeof raw.destination_empty !== 'boolean' ||
      raw.destination_records !== total(raw.destination_table_counts) ||
      raw.destination_empty !== (raw.destination_records === 0) ||
      raw.approval_eligible !== (raw.dry_run_passed && raw.destination_empty) ||
      raw.status !== (raw.approval_eligible ? 'ready_for_approval' : 'blocked') ||
      raw.migration_execution_authorized !== false || raw.destination_writes !== 0 || raw.live_api_requests !== 0 ||
      !Array.isArray(raw.execution_blockers) || !raw.execution_blockers.every(x => typeof x === 'string') ||
      !isDate(raw.expires_at_utc) || raw.dry_run_performed !== true ||
      (raw.dry_run_passed === true && (raw.transformation_passed !== true || raw.constraint_validation_passed !== true ||
        !isCounts(raw.expected_table_counts) || !isCounts(raw.transformed_table_counts) ||
        !sameCounts(raw.expected_table_counts, raw.transformed_table_counts) ||
        raw.source_records !== total(raw.expected_table_counts) || raw.transformed_records !== raw.source_records ||
        !validVerification(raw.record_verification, raw.expected_table_counts, raw.transformed_table_counts) ||
        !raw.record_verification.passed || raw.record_verification.expected_fields !== expectedFieldCount(raw.expected_table_counts) || !validFinance(raw.financial_reconciliation) || !raw.financial_reconciliation.passed ||
        raw.license_plate_collision_count !== 0 || !Array.isArray(raw.constraint_errors) || raw.constraint_errors.length !== 0)) ||
      !raw.execution_blockers.includes('Separate human approval is required.') ||
      !raw.execution_blockers.includes('Execution is not available.')) {
    throw new Error('Unexpected preflight response. No execution is permitted.')
  }
  return raw as unknown as ExecutionPreflight
}

async function checkWriteGate(preflight: ExecutionPreflight, destination: DestinationObservation, stage: 'approve' | 'execute') {
  checkDestination(destination)
  if (!destination.destination_empty || !destination.execution_enabled ||
      preflight.destination_sha256 !== destination.destination_sha256 ||
      !sameCounts(preflight.destination_table_counts, destination.destination_table_counts)) {
    throw new Error('An empty enabled isolated destination matching the preflight is required.')
  }
  const observed = await fetchDestination()
  if (!observed.destination_empty || !observed.execution_enabled ||
      observed.destination_sha256 !== destination.destination_sha256) {
    throw new Error('Destination changed or execution is disabled. Refresh before continuing.')
  }
  const status = await fetchExecutionStatus()
  if (stage === 'approve' ? !status.pending_preflight : !status.active_approval || !status.execution_available) {
    throw new Error('Required server-issued preflight or approval is not active.')
  }
}
export async function approveExecution(candidate: Candidate, preflight: ExecutionPreflight, destination: DestinationObservation,
    confirmed: boolean, phrase: string): Promise<ExecutionApproval> {
  requireConfirmation(confirmed)
  checkCandidate(candidate)
  checkExecutionPreflight(preflight, candidate)
  if (phrase !== 'migrato_execution' || !preflight.approval_eligible || !unexpired(preflight.expires_at_utc)) {
    throw new Error('Approval requires the exact destination and a fresh eligible preflight.')
  }
  await checkWriteGate(preflight, destination, 'approve')
  if (!unexpired(preflight.expires_at_utc)) throw new Error('Preflight expired. Refresh before continuing.')
  const raw = await request('/approve', {
    ...requestCandidate(candidate), preflight_sha256: preflight.preflight_sha256,
    source_snapshot_sha256: preflight.source_snapshot_sha256,
    destination_sha256: preflight.destination_sha256, confirm_destination: 'migrato_execution',
  })
  return checkApproval(raw, candidate, preflight)
}
function checkApproval(raw: unknown, candidate: Candidate, preflight: ExecutionPreflight): ExecutionApproval {
  if (!isObject(raw) || !safeRead(raw) || !matchesCandidate(raw, candidate) ||
      raw.mode !== 'isolated_execution_approval' || !exactDestination(raw.destination) ||
      !exactDestination(raw.destination_identity) || raw.approval_storage !== 'server_process_memory' ||
      raw.status !== 'approved_execution_locked' || raw.approved !== true ||
      raw.approval_scope !== 'isolated_candidate_only' || raw.approved_by !== 'local_demo_user' ||
      raw.execution_available !== false || raw.migration_execution_authorized !== false ||
      raw.destination_writes !== 0 || raw.live_api_requests !== 0 ||
      raw.preflight_sha256 !== preflight.preflight_sha256 ||
      raw.artifact_sha256 !== candidate.artifact_sha256 || raw.review_sha256 !== candidate.review_sha256 ||
      raw.plan_sha256 !== candidate.plan_sha256 || raw.source_snapshot_sha256 !== preflight.source_snapshot_sha256 ||
      raw.destination_sha256 !== preflight.destination_sha256 ||
      !isDigest(raw.approval_sha256) || !isDate(raw.expires_at_utc)) {
    throw new Error('Unexpected human approval response. Do not attempt execution.')
  }
  return raw as unknown as ExecutionApproval
}

export async function executeApproved(candidate: Candidate, preflight: ExecutionPreflight, approval: ExecutionApproval,
    destination: DestinationObservation, confirmed: boolean, phrase: string): Promise<ExecutionCommit> {
  requireConfirmation(confirmed)
  checkCandidate(candidate)
  checkExecutionPreflight(preflight, candidate)
  checkApproval(approval, candidate, preflight)
  if (phrase !== 'EXECUTE INTO migrato_execution' || !preflight.approval_eligible ||
      preflight.destination_empty !== true || !unexpired(approval.expires_at_utc)) {
    throw new Error('Migration is not eligible for execution.')
  }
  await checkWriteGate(preflight, destination, 'execute')
  if (!unexpired(approval.expires_at_utc)) throw new Error('Approval expired. Refresh before continuing.')
  const raw = await request('/execute', {
    ...requestCandidate(candidate), preflight_sha256: preflight.preflight_sha256,
    source_snapshot_sha256: preflight.source_snapshot_sha256, destination_sha256: preflight.destination_sha256,
    confirm_destination: 'migrato_execution', approval_sha256: approval.approval_sha256,
    confirm_execution: 'EXECUTE INTO migrato_execution',
  })
  if (!isObject(raw) || raw.status !== 'committed' || raw.scenario !== 'parking_clean_v1' ||
      raw.mode !== 'isolated_transactional_execution' || raw.synthetic !== true ||
      raw.approved_by !== 'local_demo_user' || raw.migration_execution_authorized !== false ||
      raw.plan_sha256 !== candidate.plan_sha256 || raw.destination_sha256 !== preflight.destination_sha256 ||
      raw.source_snapshot_sha256 !== preflight.source_snapshot_sha256 ||
      !isCount(raw.inserted_records) || raw.inserted_records !== preflight.source_records || raw.inserted_records === 0 ||
      raw.source_records !== raw.inserted_records || !isCounts(raw.table_counts) ||
      total(raw.table_counts) !== raw.inserted_records || raw.destination_writes !== raw.inserted_records ||
      raw.live_api_requests !== 0 || raw.postcommit_verification_pending !== true ||
      raw.execution_available !== false || !sameCounts(raw.table_counts, preflight.expected_table_counts) || raw.approval_sha256 !== approval.approval_sha256 ||
      raw.preflight_sha256 !== preflight.preflight_sha256 ||
      !validVerification(raw.record_verification, raw.table_counts, raw.table_counts) || !raw.record_verification.passed ||
      raw.record_verification.expected_fields !== expectedFieldCount(raw.table_counts) ||
      !validFinance(raw.financial_reconciliation) || !raw.financial_reconciliation.passed) {
    throw new Error('Commit response could not be validated. Inspect the destination before taking further action.')
  }
  return raw as unknown as ExecutionCommit
}

export async function verifyDestination(candidate: Candidate, destination: DestinationObservation, confirmed: boolean): Promise<PersistedVerification> {
  requireConfirmation(confirmed)
  checkDestination(destination)
  const raw = await request('/verify', {
    ...requestCandidate(candidate), destination_sha256: destination.destination_sha256,
  })
  if (!isObject(raw) || !safeRead(raw) || !matchesCandidate(raw, candidate) ||
      raw.mode !== 'read_only_persisted_destination_verification' || raw.approved !== false ||
      raw.source !== candidate.source || raw.candidate_tables !== candidate.candidate_tables || raw.candidate_fields !== candidate.candidate_fields ||
      !exactDestination(raw.destination) || !exactDestination(raw.destination_identity) ||
      !['destination_verified','verification_failed'].includes(String(raw.status)) ||
      typeof raw.verification_passed !== 'boolean' ||
      raw.status !== (raw.verification_passed ? 'destination_verified' : 'verification_failed') ||
      raw.historical_commit_proven !== false || raw.execution_available !== false ||
      raw.destination_writes !== 0 || raw.live_api_requests !== 0 ||
      raw.destination_sha256 !== destination.destination_sha256 || raw.plan_sha256 !== candidate.plan_sha256 ||
      !isDigest(raw.verification_sha256) || !isDigest(raw.destination_snapshot_sha256) ||
      !isDigest(raw.source_snapshot_sha256) || !isCounts(raw.destination_table_counts) ||
      !isCounts(raw.expected_table_counts) || !isCount(raw.destination_records) ||
      raw.destination_records !== total(raw.destination_table_counts) ||
      !isCount(raw.source_records) || !isObject(raw.record_verification) || !isObject(raw.financial_reconciliation) ||
      !isDate(raw.verified_at_utc) || typeof raw.candidate_dry_run_passed !== 'boolean' ||
      typeof raw.constraint_validation_passed !== 'boolean' || !Array.isArray(raw.constraint_errors)) {
    throw new Error('Unexpected persisted verification response. Do not rely on its results.')
  }
  if (raw.destination_empty !== (raw.destination_records === 0) ||
      raw.source_records !== total(raw.expected_table_counts) ||
      !raw.constraint_errors.every(item => typeof item === 'string') ||
      raw.constraint_validation_passed !== (raw.constraint_errors.length === 0) ||
      !validVerification(raw.record_verification, raw.expected_table_counts, raw.destination_table_counts) ||
      raw.record_verification.expected_fields !== expectedFieldCount(raw.expected_table_counts) || !validFinance(raw.financial_reconciliation)) {
    throw new Error('Verification metrics are inconsistent. Do not treat this destination as verified.')
  }
  const passed = raw.source_records > 0 && raw.candidate_dry_run_passed &&
    raw.constraint_validation_passed && raw.record_verification.passed && raw.financial_reconciliation.passed &&
    sameCounts(raw.expected_table_counts, raw.destination_table_counts)
  if (raw.verification_passed !== passed) {
    throw new Error('Verification metrics are inconsistent. Do not treat this destination as verified.')
  }
  return raw as unknown as PersistedVerification
}

export function downloadEvidence(value: object, filename: string) {
  const url = URL.createObjectURL(new Blob([rawEvidence.get(value) ?? JSON.stringify(value, null, 2)], { type: 'application/json' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
