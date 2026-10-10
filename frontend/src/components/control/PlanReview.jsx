import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'

// What a person may change on each kind of step before it runs. Numbers are sent as numbers.
const FIELDS = {
  create_contact: [['name', 'Name'], ['company', 'Company'], ['email', 'Email'], ['phone', 'Phone'], ['stage', 'Stage']],
  create_invoice: [['customer', 'Customer'], ['amount', 'Amount ($)', true]],
  issue_refund: [['invoice_id', 'Invoice'], ['amount', 'Amount ($)', true]],
  send_discount_offer: [['customer', 'Account'], ['discount_pct', 'Discount (%)', true]],
  create_campaign_draft: [['query', 'Goal'], ['title', 'Name'], ['stage', 'Audience stage']],
  create_webinar_draft: [['query', 'Topic'], ['title', 'Title']],
  create_event: [['title', 'Title'], ['when', 'When']],
}
const KIND = { write: ['Changes data', 'write'], read: ['Reads only', 'read'], prepare: ['Prepares, sends nothing', 'read'] }
const CHECK_ICON = { pass: '✓', warn: '!', block: '✗' }
const changed = () => window.dispatchEvent(new Event('nexus:changed'))

function EditStep({ step, onSave, onCancel, busy }) {
  const fields = FIELDS[step.tool] || []
  const [vals, setVals] = useState(() => Object.fromEntries(fields.map(([k]) => [k, step.args[k] ?? ''])))
  const save = () => {
    const args = {}
    for (const [k, , num] of fields) {
      const v = vals[k]
      if (String(v ?? '') === String(step.args[k] ?? '')) continue            // untouched
      args[k] = v === '' ? '' : num ? Number(v) : v
    }
    onSave(args)
  }
  return (
    <div className="pr-edit">
      {fields.map(([k, label, num]) => (
        <label key={k}>
          <span>{label}</span>
          <input type={num ? 'number' : 'text'} step="any" min={num ? 0 : undefined} value={vals[k]} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} />
        </label>
      ))}
      <div className="pr-edit-foot">
        <span>Saving makes a new version of the plan. Anything already approved for the old one is withdrawn.</span>
        <button className="btn small" onClick={onCancel}>Cancel</button>
        <button className="btn small primary" disabled={busy} onClick={save}>Save as a new version</button>
      </div>
    </div>
  )
}

export default function PlanReview({ task }) {
  const toast = useToast()
  const p = task.plan
  const [editing, setEditing] = useState(null)
  const [busy, setBusy] = useState(false)

  async function call(path, method, body, ok) {
    setBusy(true)
    try {
      await api(`/api/tasks/${task.id}/${path}`, { method, body: JSON.stringify(body || {}) })
      if (ok) toast(ok)
      setEditing(null)
      changed()
    } catch (e) {
      toast(e.message)
      changed()
    } finally {
      setBusy(false)
    }
  }

  const waiting = task.status === 'Awaiting approval'
  const writes = p.steps.filter((s) => s.kind === 'write').length
  return (
    <section className="pr" aria-label="Plan review">
      <div className="pr-head">
        <div>
          <h2>{waiting ? 'Waiting for approval' : 'Review the plan'}</h2>
          <p>
            {waiting
              ? 'A step needs a manager’s approval. The approval covers exactly this version. If you change the plan, it is withdrawn.'
              : 'Nothing has been changed yet. Check what each step would touch, then run the plan.'}
          </p>
        </div>
        <span className="pr-ver" title={p.hash}>v{p.version} · #{p.hash.slice(0, 8)}</span>
      </div>

      <div className="pr-sum">
        <span><b>{writes}</b> change{writes === 1 ? '' : 's'}</span>
        <span><b>{p.approvalsNeeded.length}</b> need{p.approvalsNeeded.length === 1 ? 's' : ''} approval</span>
        <span className={p.blockedCount ? 'bad' : ''}><b>{p.blockedCount}</b> blocked</span>
      </div>

      {p.steps.map((s) => {
        const [kindLabel, kindTone] = KIND[s.kind] || KIND.read
        const canEdit = p.editable && FIELDS[s.tool]
        return (
          <article key={s.index} className={'pr-step' + (s.blocked ? ' blocked' : '')}>
            <div className="pr-step-top">
              <span className="pr-n">{s.index + 1}</span>
              <div className="pr-grow">
                <b>{s.name}</b>
                <div className="pr-tags">
                  <i className={'pr-kind ' + kindTone}>{kindLabel}</i>
                  {s.approval ? <i className="pr-kind appr" title={s.approval.reason}><Icon name="shield" size={9} /> Needs approval · {s.approval.risk} risk{s.approval.amount ? ` · ${s.approval.amount}` : ''}</i> : null}
                  {s.blocked ? <i className="pr-kind blocked">Blocked</i> : null}
                </div>
              </div>
              {canEdit ? <button className="link-btn" onClick={() => setEditing(editing === s.index ? null : s.index)}>{editing === s.index ? 'Close' : 'Edit'}</button> : null}
              {p.editable && p.steps.length > 1 ? (
                <button className="link-btn danger" disabled={busy} onClick={() => window.confirm(`Remove “${s.name}” from the plan?`) && call('plan', 'PATCH', { remove: [s.index] }, 'Step removed. This is a new version of the plan.')}>
                  Remove
                </button>
              ) : null}
            </div>
            <div className="pr-targets">
              {s.targets.map((t, i) => (
                <div key={i}>
                  <span>{t.type}</span>
                  <b>{t.label}</b>
                  {t.note ? <small>{t.note}</small> : null}
                </div>
              ))}
            </div>
            <div className="pr-outcome"><span>EXPECTED</span> {s.outcome}</div>
            <div className="pr-checks">
              {s.checks.map((c) => (
                <span key={c.name} className={'pr-chk ' + c.status} title={c.message}>
                  {CHECK_ICON[c.status]} {c.name}
                </span>
              ))}
            </div>
            {s.checks.filter((c) => c.status !== 'pass').map((c) => (
              <div key={c.name} className={'pr-why ' + c.status}>{c.message}</div>
            ))}
            {editing === s.index ? <EditStep step={s} busy={busy} onCancel={() => setEditing(null)} onSave={(args) => (Object.keys(args).length ? call('plan', 'PATCH', { steps: [{ index: s.index, args }] }, 'Plan updated to a new version. Review it again.') : setEditing(null))} /> : null}
          </article>
        )
      })}

      {p.awaitingReview ? (
        <div className="pr-foot">
          <button className="btn danger" disabled={busy} onClick={() => window.confirm('Reject this plan? Nothing will be changed.') && call('reject-plan', 'POST', {}, 'Plan rejected. Nothing was changed.')}>
            Reject plan
          </button>
          <span className="pr-grow pr-hint">
            {p.canExecute ? (p.approvalsNeeded.length ? 'Running it will pause at the steps that need approval.' : 'Running it changes the records listed above.') : 'Fix or remove the blocked steps to run it.'}
          </span>
          <button className="btn primary" disabled={busy || !p.canExecute} onClick={() => call('execute', 'POST', { planHash: p.hash }, 'Plan started.')}>
            <Icon name="play" /> Run this plan
          </button>
        </div>
      ) : null}
    </section>
  )
}
