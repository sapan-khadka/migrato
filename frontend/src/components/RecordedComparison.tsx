import { useEffect, useMemo, useState } from 'react'
import {
  AlertCircle, ArrowRight, CheckCircle2, ChevronDown, ChevronRight,
  CircleHelp, Clock3, FileCheck2, GitCompareArrows,
  LoaderCircle, RefreshCcw, ShieldCheck, Sparkles,
} from 'lucide-react'
import type { TableMapping } from '../lib/api'
import { fetchRecordedProposal } from '../lib/recorded'
import type { RecordedProposal, RecordedStage, StructuredSuggestion } from '../lib/recorded'
import './RecordedComparison.css'

type CompareMode = 'ai' | 'compare'

type Props = {
  mode: CompareMode
  mappings: TableMapping[]
  selected: string | null
  onSelected: (value: string) => void
}

const fmt = new Intl.NumberFormat('en-US')
const operationLabels: Record<StructuredSuggestion['operation'], string> = {
  copy: 'Direct copy',
  split_name: 'Split full name',
  normalize_plate: 'Normalize plate',
  dollars_to_cents: 'Dollars → cents',
  stable_uuid: 'Deterministic UUID',
  enum_map: 'Map status codes',
  outstanding_cents: 'Compute outstanding balance',
  unknown: 'Unresolved operation',
}

function formatInput(input: StructuredSuggestion['inputs'][number], sourceTable: string | null) {
  if (input.kind === 'sum') {
    return `SUM(${input.table}.${input.value_column}) by ${input.foreign_key} → ${input.local_key}`
  }
  return `${input.table ?? sourceTable ?? '?'} . ${input.column ?? '?'}`
}

function SourceComparison({ traditional, ai, stage }: {
  traditional: TableMapping | undefined
  ai: StructuredSuggestion[]
  stage: RecordedStage
}) {
  const top = traditional?.candidates[0]
  const sourceNames = [...new Set(ai.map((field) => field.source_table).filter(Boolean))]
  const source = sourceNames.length === 1 ? sourceNames[0] : sourceNames.join(', ') || 'Unresolved'

  return (
    <div className="recorded-source-grid">
      {traditional && <div className="recorded-source-card">
        <span className="recorded-card-heading"><GitCompareArrows size={15} /> Conventional similarity ranking</span>
        <span className="recorded-caption">Top-ranked source table</span>
        <strong className="recorded-mono">{top?.source_table ?? 'No candidate'}</strong>
        <span className="recorded-score">{top ? `${Math.round(top.score * 100)}% heuristic similarity` : 'No score'}</span>
        <p>Candidate only. This is not a semantic correctness probability.</p>
      </div>}
      <div className="recorded-source-card recorded-ai-card">
        <span className="recorded-card-heading"><Sparkles size={15} /> Recorded AI suggestion</span>
        <span className="recorded-caption">Source table in the {stage} proposal</span>
        <strong className="recorded-mono">{source}</strong>
        <span className="recorded-score">{ai.length} target fields described</span>
        <p>Recorded result from a synthetic experiment; no live model call.</p>
      </div>
    </div>
  )
}

function FieldDetail({ suggestion, referenceMatch }: { suggestion: StructuredSuggestion; referenceMatch: boolean | undefined }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <div className="recorded-field">
      <button
        className="recorded-field-button"
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <span className="recorded-field-leading">
          {expanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
          <span className="recorded-mono">{suggestion.target_column}</span>
        </span>
        <span className="recorded-operation">{operationLabels[suggestion.operation]}</span>
        <span className={`recorded-small-flag ${suggestion.needs_review ? 'review' : 'resolved'}`}>
          {suggestion.needs_review ? 'Review' : 'Resolved'}
        </span>
      </button>
      {expanded && (
        <div className="recorded-field-expanded">
          <p>{suggestion.explanation}</p>
          <div className="recorded-field-meta"><span>Source table</span><code>{suggestion.source_table ?? 'Unresolved'}</code></div>
          <div className="recorded-field-meta"><span>Inputs</span><div>{suggestion.inputs.map((input, index) => <code key={index}>{formatInput(input, suggestion.source_table)}</code>)}</div></div>
          {suggestion.namespace && <div className="recorded-field-meta"><span>UUID namespace</span><code>{suggestion.namespace}</code></div>}
          {suggestion.part && <div className="recorded-field-meta"><span>Name component</span><code>{suggestion.part}</code></div>}
          {suggestion.enum_entries && suggestion.enum_entries.length > 0 && (
            <div className="recorded-field-meta"><span>Enum translations</span><div>{suggestion.enum_entries.map((entry) => <code key={entry.source_value}>{entry.source_value} → {entry.target_value}</code>)}</div></div>
          )}
          <div className="recorded-field-meta"><span>Model self-reported confidence</span><strong>{Math.round(suggestion.confidence * 100)}%</strong></div>
          <div className="recorded-field-meta"><span>Exact reference-plan match</span><strong>{referenceMatch === undefined ? 'Not evaluated' : referenceMatch ? 'Matched' : 'Not matched'}</strong></div>
          <p className="recorded-context">Confidence is model-generated, not calibrated. Reference matching is a synthetic, held-out evaluation—not a guarantee of correctness.</p>
        </div>
      )}
    </div>
  )
}

export function RecordedComparison({ mode, mappings, selected, onSelected }: Props) {
  const [stage, setStage] = useState<RecordedStage>('initial')
  const [reports, setReports] = useState<{ initial: RecordedProposal; revised: RecordedProposal } | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)
  const [showAllQuestions, setShowAllQuestions] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      fetchRecordedProposal('initial', controller.signal),
      fetchRecordedProposal('revised', controller.signal),
    ]).then(([initial, revised]) => {
      if (controller.signal.aborted) return
      setReports({ initial, revised })
      setError(null)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Unable to load recorded evidence')
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [revision])

  const currentTable = mappings.find((item) => item.target_table === selected) ?? mappings[0]
  const report = reports?.[stage]
  const fields = useMemo(() => report?.proposal.suggestions.filter((item) => item.target_table === currentTable?.target_table) ?? [], [report, currentTable?.target_table])
  const evaluation = report?.evaluation.field_results.filter((item) => item.target_table === currentTable?.target_table) ?? []
  const matched = evaluation.filter((item) => item.fully_correct).length
  const review = fields.filter((item) => item.needs_review).length

  return (
    <section className="recorded-workspace" aria-label="Recorded AI mapping comparison">
      <div className="recorded-banner">
        <div><Sparkles size={18} /><div><strong>AI-assisted planning evidence</strong><p>Recorded model output. Synthetic scenario, review-only. No provider requests or database writes.</p></div></div>
        <span className="recorded-pill"><ShieldCheck size={13} /> Recorded experiment</span>
      </div>

      <div className="recorded-stage-bar">
        <div className="recorded-stage-tabs" role="group" aria-label="Recorded proposal stage">
          <button type="button" className={stage === 'initial' ? 'active' : ''} aria-pressed={stage === 'initial'} onClick={() => setStage('initial')}>Initial AI proposal</button>
          <button type="button" className={stage === 'revised' ? 'active' : ''} aria-pressed={stage === 'revised'} onClick={() => setStage('revised')}>After human clarification</button>
        </div>
        <span className="recorded-inline-note"><Clock3 size={13} /> Archived planning evidence</span>
      </div>

      {loading && <div className="recorded-state" role="status"><LoaderCircle className="spin" size={21} /> Loading recorded AI evidence…</div>}
      {error && !loading && <div className="recorded-state recorded-error" role="alert"><AlertCircle size={19} /> {error} <button type="button" onClick={() => {setLoading(true); setError(null); setRevision((value) => value + 1)}}><RefreshCcw size={14} /> Retry</button></div>}

      {reports && !loading && report && (
        <>
          <div className="recorded-metrics">
            <div><span>Exact reference matches</span><strong>{report.evaluation.fully_correct_fields} / {report.evaluation.expected_fields}</strong><small>{report.evaluation.fully_correct_percent}% of fields in this scenario</small></div>
            <div><span>Fields requiring review</span><strong>{report.proposal.suggestions.filter((item) => item.needs_review).length}</strong><small>Across 30 destination fields</small></div>
            <div><span>Unresolved questions</span><strong>{report.proposal.questions.length}</strong><small>{report.proposal.assumptions.length} assumptions</small></div>
            <div><span>Recorded model tokens</span><strong>{fmt.format(report.recorded_usage.total_tokens)}</strong><small>Historical generation, not this visit</small></div>
          </div>
          <p className="recorded-comparability"><CircleHelp size={15} /> AI exact field matching and traditional table similarity are different metrics. Do not compare their percentages as equivalent accuracy.</p>
          <div className="recorded-layout">
            <aside className="recorded-table-rail" aria-label="AI target tables">
              <div className="recorded-rail-heading">TARGET TABLES <span>{mappings.length}</span></div>
              {mappings.map((item) => {
                const hits = report.evaluation.field_results.filter((field) => field.target_table === item.target_table)
                const correct = hits.filter((field) => field.fully_correct).length
                return (
                  <button key={item.target_table} type="button" aria-pressed={item.target_table === currentTable?.target_table} className={`recorded-table-option ${item.target_table === currentTable?.target_table ? 'active' : ''}`} onClick={() => onSelected(item.target_table)}>
                    <span className="recorded-mono">{item.target_table}</span>
                    <small>{correct}/{hits.length} exact fields</small>
                  </button>
                )
              })}
            </aside>
            <div className="recorded-main-detail">
              <div className="recorded-detail-title"><div><span className="micro-label">DESTINATION TABLE</span><h3>{currentTable?.target_table ?? 'No table selected'}</h3></div><span className="recorded-pill">{matched}/{evaluation.length} exact matches</span></div>
              {mode === 'compare' && <SourceComparison traditional={currentTable} ai={fields} stage={stage} />}
              {mode === 'ai' && <SourceComparison traditional={undefined} ai={fields} stage={stage} />}
              <div className="recorded-field-heading"><strong>AI transformation proposals</strong><span>{fields.length} fields · {review} flagged for review</span></div>
              <div className="recorded-field-list" key={`${stage}:${currentTable?.target_table}`}>
                {fields.map((item) => (
                  <FieldDetail
                    key={`${item.target_table}.${item.target_column}`}
                    suggestion={item}
                    referenceMatch={evaluation.find((row) => row.target_column === item.target_column)?.fully_correct}
                  />
                ))}
              </div>
              <div className="recorded-final-note"><FileCheck2 size={16}/><p>Review-only evidence. Even the clarified proposal is <strong>not approved</strong> for execution. Ground-truth field matches were computed offline against this synthetic scenario.</p></div>
            </div>
          </div>
          <div className="recorded-clarifications">
            <div className="recorded-clarification-header"><div><h3>Business-rule clarification</h3><p>Understand what was uncertain in the original proposal and what the prior revision resolved.</p></div><span className="recorded-pill">{stage === 'initial' ? 'Pending at this stage' : 'Resolved in recorded revision'}</span></div>
            {report.proposal.questions.length === 0 && report.proposal.assumptions.length === 0 ? (
              <p className="recorded-clear"><CheckCircle2 size={17}/> No outstanding questions or assumptions in the recorded revised proposal. No migration approval is implied.</p>
            ) : (
              <>
                <div className="recorded-qa-summary"><span>{report.proposal.questions.length} questions</span><span>{report.proposal.assumptions.length} assumptions</span><button type="button" onClick={() => setShowAllQuestions((value) => !value)} aria-expanded={showAllQuestions}>{showAllQuestions ? 'Hide details' : 'Read details'} {showAllQuestions ? <ChevronDown size={14}/> : <ChevronRight size={14}/>}</button></div>
                {showAllQuestions && (
                  <div className="recorded-qa-grid"><div><h4>Questions</h4>{report.proposal.questions.map((question, index) => <p key={index}><CircleHelp size={14}/>{question}</p>)}</div><div><h4>Assumptions</h4>{report.proposal.assumptions.map((assumption, index) => <p key={index}><AlertCircle size={14}/>{assumption}</p>)}</div></div>
                )}
              </>
            )}
            {stage === 'initial' && <button type="button" className="recorded-transition" onClick={() => {setStage('revised'); setShowAllQuestions(false)}}>See recorded revision after clarification <ArrowRight size={15} /></button>}
          </div>
          <p className="recorded-provenance">Model: {report.model} · Original artifact SHA-256: {report.provenance.original_sha256.slice(0, 16)}… · Historical elapsed time: {report.recorded_elapsed_seconds.toFixed(1)}s · Zero new calls in this view.</p>
        </>
      )}
    </section>
  )
}
