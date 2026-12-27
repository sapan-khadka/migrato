import { useEffect, useId, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import { AlertCircle, CheckCircle2, ClipboardCheck, Download, FileText, LoaderCircle, RotateCcw, ShieldCheck } from 'lucide-react'
import {
  loadClarificationTemplate,
  prepareClarifications,
} from '../lib/clarifications'
import type { ClarificationTemplate, EditableRule, PreparedClarification, PreparedResponse } from '../lib/clarifications'
import './BusinessClarificationEditor.css'

const categoryTitles: Record<string, string> = {
  identity: 'Identity and stable UUIDs',
  citation_status: 'Citation status codes',
  permit_types: 'Permit type values',
  person_names: 'Person-name structure',
  currency: 'Currency and unit conversion',
  financial_balance: 'Outstanding balance',
  timestamps: 'Timestamps and timezones',
  license_plates: 'License-plate normalization',
}

export function BusinessClarificationEditor({ onPreparedChange, locked = false }: {
  onPreparedChange?: (document: PreparedClarification | null) => void
  locked?: boolean
} = {}) {
  const editorId = useId()
  const [template, setTemplate] = useState<ClarificationTemplate | null>(null)
  const [rules, setRules] = useState<EditableRule[]>([])
  const [loading, setLoading] = useState(true)
  const [preparing, setPreparing] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [prepared, setPrepared] = useState<PreparedResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState(false)
  const generation = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    loadClarificationTemplate(controller.signal)
      .then((loaded) => {
        if (controller.signal.aborted) return
        setTemplate(loaded)
        setRules(loaded.rules.map((item) => ({ id: item.id, requirement: '' })))
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Unable to load template')
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => { controller.abort(); generation.current += 1 }
  }, [])

  function invalidate() {
    generation.current += 1
    setConfirmed(false)
    setPrepared(null)
    onPreparedChange?.(null)
    setPreparing(false)
    setPreview(false)
    setError(null)
  }

  function updateRule(id: string, requirement: string) {
    if (locked) return
    invalidate()
    setRules((existing) => existing.map((item) => item.id === id ? { ...item, requirement } : item))
  }

  function loadSamples() {
    if (!template || locked) return
    invalidate()
    setRules(template.rules.map(({ id, sample_requirement }) => ({ id, requirement: sample_requirement })))
  }

  function clearAll() {
    if (locked) return
    invalidate()
    setRules((existing) => existing.map((item) => ({ ...item, requirement: '' })))
  }

  async function prepare() {
    if (!template || !complete || !confirmed || preparing || locked) return
    const ticket = ++generation.current
    const snapshot = rules.map((rule) => ({ ...rule, requirement: rule.requirement.trim() }))
    setPreparing(true)
    setPrepared(null)
    onPreparedChange?.(null)
    setError(null)
    try {
      const result = await prepareClarifications(snapshot)
      if (generation.current !== ticket) return
      if (result.clarifications.rules.some((rule, index) =>
        rule.id !== snapshot[index].id || rule.requirement !== snapshot[index].requirement)) {
        throw new Error('Server returned different requirements')
      }
      setPrepared(result)
      onPreparedChange?.(result.clarifications)
      setPreview(false)
    } catch (cause: unknown) {
      if (generation.current === ticket) setError(cause instanceof Error ? cause.message : 'Unable to prepare requirements')
    } finally {
      if (generation.current === ticket) setPreparing(false)
    }
  }

  function downloadDocument() {
    if (!prepared) return
    const json = JSON.stringify(prepared.clarifications, null, 2) + '\n'
    const objectUrl = URL.createObjectURL(new Blob([json], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = 'migrato-business-clarifications.json'
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
  }

  const completeCount = rules.filter((item) => item.requirement.trim().length > 0 && item.requirement.trim().length <= 1500).length
  const complete = rules.length === 8 && completeCount === 8

  return (
    <section className="clarification-editor" aria-label="Editable migration business requirements">
      <div className="clarification-editor-head">
        <div className="clarification-headline">
          <span className="clarification-kicker"><FileText size={15} /> LOCAL BUSINESS RULE EDITOR</span>
          <h3>Define the business semantics.</h3>
          <p>These answers belong to your current draft, not the recorded AI experiment. The editor does not generate or revise AI mappings.</p>
        </div>
        <span className="clarification-scope"><ShieldCheck size={14} /> Planning only</span>
      </div>

      {loading && <div className="clarification-message"><LoaderCircle className="spin" size={17} /> Loading sample requirements…</div>}
      {error && <div className="clarification-error" role="alert"><AlertCircle size={17} /> {error}</div>}

      {template && !loading && (
        <>
          <div className="clarification-progress">
            <div><strong>{completeCount} / 8</strong><span>requirements completed</span></div>
            <div className="clarification-actions">
              <button type="button" onClick={loadSamples} disabled={locked}><RotateCcw size={14} /> Load sample rules</button>
              <button type="button" onClick={clearAll} disabled={locked}>Clear all</button>
            </div>
          </div>
          <div className="clarification-progress-track" aria-label={`${completeCount} of 8 requirements complete`}>
            <div style={{ width: `${completeCount * 12.5}%` }} />
          </div>
          <p className="clarification-template-note">Sample rules apply only to this synthetic parking dataset. Confirm that they match the source system before using them for planning.</p>
          <div className="clarification-rule-grid">
            {template.rules.map((item, index) => (
              <div className="clarification-rule" key={item.id}>
                <label htmlFor={`${editorId}-${item.id}`}>
                  <span><small>{item.id} · {String(index + 1).padStart(2, '0')}</small><strong>{categoryTitles[item.category] ?? item.category}</strong></span>
                  {rules[index]?.requirement.trim() ? <CheckCircle2 size={16} aria-label="Filled" /> : <span className="clarification-required">Required</span>}
                </label>
                <textarea
                  id={`${editorId}-${item.id}`}
                  disabled={locked}
                  value={rules[index]?.requirement ?? ''}
                  maxLength={1500}
                  rows={4}
                  placeholder="Describe the authoritative business requirement…"
                  onChange={(event: ChangeEvent<HTMLTextAreaElement>) => updateRule(item.id, event.target.value)}
                />
                <span className="clarification-character-count">{rules[index]?.requirement.length ?? 0} / 1500</span>
              </div>
            ))}
          </div>
          <div className="clarification-confirm-panel">
            <label className="clarification-confirm">
              <input
                type="checkbox"
                checked={confirmed}
                disabled={!complete || locked}
                onChange={(event: ChangeEvent<HTMLInputElement>) => { if (locked) return; invalidate(); setConfirmed(event.target.checked) }}
              />
              <span>I confirm these requirements for <strong>migration planning only</strong>. This does not approve or execute a migration.</span>
            </label>
            <div className="clarification-submit-row">
              <button type="button" className="clarification-submit" disabled={!complete || !confirmed || preparing || locked} onClick={() => { void prepare() }}>
                {preparing ? <LoaderCircle size={16} className="spin" /> : <ClipboardCheck size={16} />}
                {preparing ? 'Preparing…' : 'Prepare confirmed requirements'}
              </button>
              <span>Local validation · 0 AI requests · 0 destination writes</span>
            </div>
          </div>
          {prepared && (
            <div className="clarification-prepared" role="status">
              <div className="clarification-prepared-title"><CheckCircle2 size={18} /><strong>Requirements prepared</strong><span>Not a migration approval</span></div>
              <p>The API returned a digest-bound document containing your eight requirements. It has not revised the AI proposal or generated a new benchmark result.</p>
              <span className="clarification-digest-label">Document SHA-256</span>
              <code className="clarification-digest">{prepared.clarifications.approval_sha256}</code>
              <div className="clarification-document-actions">
                <button type="button" onClick={downloadDocument}><Download size={15} /> Download JSON</button>
                <button type="button" onClick={() => setPreview((open) => !open)}>{preview ? 'Hide' : 'Inspect'} prepared document</button>
              </div>
              {preview && <textarea className="clarification-json" readOnly aria-label="Prepared clarification JSON" rows={11} value={JSON.stringify(prepared.clarifications, null, 2)} />}
            </div>
          )}
        </>
      )}
    </section>
  )
}
