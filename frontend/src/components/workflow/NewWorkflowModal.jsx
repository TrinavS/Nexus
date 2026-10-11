import { useEffect, useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { MODULE_ICON, TRIGGER_ICON } from '../automation/flowTree'
import { TYPES } from './nodeTypes'
import EvidenceList from '../ui/EvidenceList'

const tone = { approval: 'o', condition: 'o', action: 'g', trigger: 'b' }

function Outline({ steps, depth = 0 }) {
  return steps.map((s) => (
    <div key={s.id} className="au-out" style={{ paddingLeft: depth * 16 }}>
      <div>
        <Icon name={s.type === 'delay' ? 'clock' : s.type === 'approval' ? 'shield' : s.type === 'condition' ? 'filter' : MODULE_ICON[s.action?.split('.')[0]] || 'spark'} size={11} /> {s.name}
        {s.type === 'condition' ? <small> · if / else</small> : null}
      </div>
      {s.type === 'condition' ? (
        <>
          <div className="au-out-branch" style={{ paddingLeft: 16 }}>then</div>
          <Outline steps={s.then} depth={depth + 2} />
          {s.else.length ? <div className="au-out-branch" style={{ paddingLeft: 16 }}>else</div> : null}
          <Outline steps={s.else} depth={depth + 2} />
        </>
      ) : null}
    </div>
  ))
}

export default function NewWorkflowModal({ onClose, onCreated }) {
  const toast = useToast()
  const { data } = useApi('/api/workflows/templates')
  const [prompt, setPrompt] = useState('')
  const [drafting, setDrafting] = useState(false)
  const [draft, setDraft] = useState(null)
  const [picked, setPicked] = useState('welcome_lead')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const templates = data?.templates ?? []
  const current = templates.find((t) => t.id === picked)

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && !busy && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose, busy])

  async function describe() {
    setDrafting(true)
    try {
      setDraft(await api('/api/workflows/ai-draft', { method: 'POST', body: JSON.stringify({ prompt }) }))
    } catch (e) {
      toast(e.message)
    } finally {
      setDrafting(false)
    }
  }

  async function create(body) {
    setBusy(true)
    try {
      onCreated(await api('/api/workflows/', { method: 'POST', body: JSON.stringify(body) }))
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  const group = (kind, title, hint) => {
    const items = templates.filter((t) => t.kind === kind)
    return (
      <>
        <div className="au-group-title">
          {title} <span>{hint}</span>
        </div>
        <div className="wf-tpls">
          {items.map((t) => (
            <button key={t.id} className={'wf-tpl' + (picked === t.id ? ' on' : '')} onClick={() => { setPicked(t.id); setDraft(null) }} aria-pressed={picked === t.id}>
              <b>{t.name}</b>
              <span>{t.description}</span>
              {kind === 'automation' ? (
                <span className="au-chips">
                  <i>{t.trigger}</i>
                  {t.modules.map((m) => (
                    <i key={m}>{m}</i>
                  ))}
                </span>
              ) : (
                <span className="wf-flow">
                  {t.types.map((ty, i) => (
                    <i key={i} className={tone[ty] || ''} title={TYPES[ty].label}>
                      <Icon name={TYPES[ty].icon} />
                    </i>
                  ))}
                </span>
              )}
            </button>
          ))}
        </div>
      </>
    )
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <section className="modal wf-modal au-new" role="dialog" aria-modal="true" aria-labelledby="wf-new-title">
        <h2 id="wf-new-title">New workflow</h2>
        <p>Describe what you want and let AI draft it, or start from a template. Nothing runs until you switch it to Active.</p>

        <div className="au-ai">
          <label htmlFor="au-prompt">
            <Icon name="spark" size={12} /> DESCRIBE IT
          </label>
          <textarea
            id="au-prompt"
            value={prompt}
            maxLength={1500}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="e.g. When a lead moves to Negotiation, wait 2 days, then email them a follow-up and tell the team."
          />
          <div className="au-ai-foot">
            <span className="crm-sub">The AI can only use the steps Nexus offers, and the result is checked like anything you build by hand.</span>
            <button className="btn primary small" disabled={drafting || !prompt.trim()} onClick={describe}>
              <Icon name="spark" /> {drafting ? 'Drafting…' : 'Draft it'}
            </button>
          </div>
          {draft ? (
            <div className="au-draft">
              <div className="au-draft-head">
                <input aria-label="Workflow name" value={draft.name} maxLength={80} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
                <span className="crm-sub">Drafted by {draft.by}</span>
              </div>
              <div className="au-out">
                <Icon name={TRIGGER_ICON[draft.definition.trigger.type]} size={11} /> <b>{draft.triggerLabel}</b>
              </div>
              <Outline steps={draft.definition.steps} />
              <EvidenceList items={draft.evidence} />
              {draft.notes.length ? (
                <ul className="au-notes">
                  {draft.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              ) : null}
              <div className="au-ai-foot">
                <span className="crm-sub">Review it first: it is created as a Draft and you can change every step.</span>
                <button className="btn primary small" disabled={busy || !draft.name.trim()} onClick={() => create({ name: draft.name, description: draft.description, definition: draft.definition, sourcePrompt: prompt })}>
                  <Icon name="check" /> Create as a draft
                </button>
              </div>
            </div>
          ) : null}
        </div>

        {group('automation', 'Automation templates', 'work across your modules, with schedules, events, branches and delays')}
        {group('inquiry', 'Inquiry reply workflows', 'qualify an inbound inquiry and send a reviewed reply')}

        <div className="config-field">
          <label htmlFor="wf-new-name">NAME (FOR A TEMPLATE)</label>
          <input id="wf-new-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder={current?.name ?? ''} />
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !current} onClick={() => create({ template: picked, name: name.trim() || current.name })}>
            Create from template
          </button>
        </div>
      </section>
    </div>
  )
}
