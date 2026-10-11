import { useRef, useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import EvidenceList from '../ui/EvidenceList'

function Step({ step, index, editable, goal, canRemove, tags, onChange, onRemove }) {
  const toast = useToast()
  const bodyRef = useRef(null)
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)
  const [evidence, setEvidence] = useState([])
  const set = (patch) => {
    setPreview(null)
    onChange({ ...step, ...patch })
  }

  function insert(tag) {
    const el = bodyRef.current
    const at = el ? el.selectionStart : step.body.length
    set({ body: step.body.slice(0, at) + tag + step.body.slice(el ? el.selectionEnd : at) })
  }

  async function showPreview() {
    try {
      setPreview(await api('/api/marketing/preview', { method: 'POST', body: JSON.stringify({ subject: step.subject, body: step.body }) }))
    } catch (e) {
      toast(e.message)
    }
  }

  async function rewrite() {
    setBusy(true)
    try {
      const { steps, draftedBy, evidence: sources } = await api('/api/marketing/ai/draft', { method: 'POST', body: JSON.stringify({ goal, emails: 1 }) })
      set({ subject: steps[0].subject, body: steps[0].body })
      setEvidence(sources || [])
      toast('Created with ' + draftedBy + '.')
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mk-step">
      <div className="mk-step-head">
        <b>Email {index + 1}</b>
        {index === 0 ? (
          <span className="mk-wait">Sent as soon as the campaign is approved</span>
        ) : (
          <span className="mk-wait">
            Wait{' '}
            <input
              type="number"
              min="0"
              max="60"
              value={step.delayDays}
              disabled={!editable}
              aria-label={`Days to wait before email ${index + 1}`}
              onChange={(e) => set({ delayDays: e.target.value === '' ? 0 : Number(e.target.value) })}
            />{' '}
            days after email {index}
          </span>
        )}
      </div>
      <div className="mk-field" style={{ marginTop: 0 }}>
        <label htmlFor={`s-sub-${index}`}>SUBJECT</label>
        <input id={`s-sub-${index}`} value={step.subject} maxLength={120} disabled={!editable} onChange={(e) => set({ subject: e.target.value })} />
      </div>
      <div className="mk-field">
        <label htmlFor={`s-body-${index}`}>MESSAGE</label>
        <textarea id={`s-body-${index}`} ref={bodyRef} value={step.body} maxLength={2000} disabled={!editable} onChange={(e) => set({ body: e.target.value })} />
        {editable ? (
          <div className="mk-tags">
            <small>Insert:</small>
            {tags.map((t) => (
              <button key={t} onClick={() => insert(t)} type="button">
                {t}
              </button>
            ))}
          </div>
        ) : null}
      </div>
      <div className="mk-tools">
        <button className="btn small" onClick={showPreview}>
          <Icon name="eye" /> Preview
        </button>
        {editable ? (
          <button className="btn small" disabled={busy || !goal} onClick={rewrite} title={goal ? '' : 'Add a goal first'}>
            <Icon name="spark" /> {busy ? 'Drafting…' : 'Rewrite from goal'}
          </button>
        ) : null}
        {editable && canRemove ? (
          <button className="btn small danger" onClick={onRemove}>
            <Icon name="trash" /> Remove
          </button>
        ) : null}
      </div>
      {preview ? (
        <div className="mk-preview">
          <small>As {preview.contact} would see it</small>
          <b>{preview.subject}</b>
          {preview.body}
        </div>
      ) : null}
      <EvidenceList items={evidence} />
    </div>
  )
}

export default function StepEditor({ steps, editable, goal, onChange }) {
  const { data: meta } = useApi('/api/marketing/meta')
  const tags = meta?.mergeTags ?? []
  const max = meta?.maxEmails ?? 1
  return (
    <>
      {steps.map((s, i) => (
        <Step
          key={i}
          step={s}
          index={i}
          editable={editable}
          goal={goal}
          canRemove={steps.length > 1}
          tags={tags}
          onChange={(next) => onChange(steps.map((x, j) => (j === i ? next : x)))}
          onRemove={() => onChange(steps.filter((_, j) => j !== i))}
        />
      ))}
      {editable && steps.length < max ? (
        <button className="btn small" onClick={() => onChange([...steps, { subject: '', body: '', delayDays: 3 }])}>
          <Icon name="plus" /> Add a follow-up email
        </button>
      ) : null}
    </>
  )
}
