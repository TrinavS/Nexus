import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'

const LINKS = { conversation: (id) => '/inbox?c=' + id, task: (id) => '/team?task=' + id }
const STATUS = { pending: 'Waiting for you', approved: 'Approved', rejected: 'Rejected', superseded: 'No longer applies' }
const changed = () => window.dispatchEvent(new Event('nexus:changed'))
const toLocalInput = (iso) => (iso ? iso.slice(0, 16) : '')

// The suggested next step for one contact: why, the records behind it, an editable draft or task, and approve / reject.
// Nothing runs until Approve. An approved email is filed on the contact as a draft; Nexus never sends it.
export default function NextAction({ contactId }) {
  const toast = useToast()
  const navigate = useNavigate()
  const [rec, setRec] = useState(null)
  const [saved, setSaved] = useState([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [draft, setDraft] = useState({ subject: '', body: '' })
  const [task, setTask] = useState(null)
  const [instruction, setInstruction] = useState('')
  const [note, setNote] = useState('')
  const [warnings, setWarnings] = useState(null)

  const adopt = useCallback((r) => {
    setRec(r)
    setWarnings(null)
    setDraft(r.draft ? { subject: r.draft.subject, body: r.draft.body } : { subject: '', body: '' })
    setTask(r.task ? { ...r.task, dueAt: toLocalInput(r.task.dueAt) } : null)
  }, [])

  const loadSaved = useCallback(() => api('/api/nba/contacts/' + contactId).then((h) => setSaved(h.savedDrafts)).catch(() => {}), [contactId])

  const writeDraft = useCallback(
    async (r, ask = '') => {
      setBusy('draft')
      try {
        const out = await api(`/api/nba/recommendations/${r.id}/draft`, { method: 'POST', body: JSON.stringify({ instruction: ask }) })
        adopt(out)
        setNote(out.note || '')
      } catch (e) {
        setError(e.message)
      } finally {
        setBusy('')
      }
    },
    [adopt],
  )

  // `alive` lets the effect cancel a load whose panel was closed or re-mounted (React dev mode mounts twice), so only one draft is written.
  const load = useCallback(async (alive = () => true) => {
    setError('')
    setBusy('load')
    try {
      const { recommendation } = await api(`/api/nba/contacts/${contactId}/recommendation`, { method: 'POST' })
      if (!alive()) return
      adopt(recommendation)
      setNote('')
      if (recommendation.action === 'prepare_followup_email' && !recommendation.draft) await writeDraft(recommendation)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy((b) => (b === 'load' ? '' : b))
    }
    loadSaved()
  }, [contactId, adopt, writeDraft, loadSaved])

  useEffect(() => {
    let live = true
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load(() => live)
    return () => {
      live = false
    }
  }, [load])

  const decided = rec && rec.id && rec.status !== 'pending'
  const isEmail = rec?.action === 'prepare_followup_email'
  const edited = isEmail && rec.draft && (draft.subject !== rec.draft.subject || draft.body !== rec.draft.body)
  const taskEdited = task && rec?.task && (task.title !== rec.task.title || task.description !== rec.task.description || task.priority !== rec.task.priority || task.dueAt !== toLocalInput(rec.task.dueAt))

  async function saveEdits() {
    setBusy('edit')
    try {
      const body = isEmail ? draft : { title: task.title, description: task.description, priority: task.priority, dueAt: task.dueAt || null }
      adopt(await api('/api/nba/recommendations/' + rec.id, { method: 'PATCH', body: JSON.stringify(body) }))
      toast('Edits saved. Nothing has been sent or created yet.')
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy('')
    }
  }

  async function approve(acknowledgeWarnings = false) {
    setBusy('approve')
    try {
      const out = await api(`/api/nba/recommendations/${rec.id}/approve`, { method: 'POST', body: JSON.stringify({ acknowledgeWarnings }) })
      adopt(out)
      toast(isEmail ? 'Draft saved on the contact. It has not been sent.' : 'Task created.')
      changed()
      loadSaved()
    } catch (e) {
      const detail = e.body || {}
      if (detail.needsAcknowledgement) {
        setWarnings(detail.warnings)
        if (window.confirm('This draft says things no record supports:\n\n• ' + detail.warnings.join('\n• ') + '\n\nHave you checked them, and do you want to save the draft anyway?')) return approve(true)
      } else if (detail.warnings) {
        setWarnings(detail.warnings)
        toast(e.message)
      } else {
        toast(e.message)
        if (detail.superseded) load()
      }
    } finally {
      setBusy('')
    }
  }

  async function reject() {
    const why = window.prompt('Reject this suggestion. Nothing will be done. Why? (optional)', '')
    if (why === null) return
    setBusy('reject')
    try {
      adopt(await api(`/api/nba/recommendations/${rec.id}/reject`, { method: 'POST', body: JSON.stringify({ note: why }) }))
      toast('Rejected. Nothing was done.')
      changed()
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy('')
    }
  }

  const shownWarnings = warnings || (isEmail && !decided ? rec?.draft?.warnings : null) || []

  return (
    <section className="nba" aria-label="Next best action">
      <h3>NEXT BEST ACTION</h3>
      {error ? <div className="nba-warn">Couldn’t work this out: {error}</div> : null}
      {!rec && !error ? <div className="crm-sub">Looking at their records…</div> : null}

      {rec ? (
        <>
          <div className="nba-top">
            <span className="nba-action">{rec.action === 'no_action' ? rec.actionLabel : rec.title}</span>
            {rec.id ? <span className={'nba-tag ' + rec.status}>{STATUS[rec.status]}</span> : null}
          </div>
          {rec.id && rec.action !== 'no_action' ? <div className="crm-sub">{rec.actionLabel}</div> : null}

          <ul className="nba-why" aria-label="Why">
            {rec.reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          <div className="nba-ev" aria-label="Records this is based on">
            <span>Based on:</span>
            {rec.evidence.map((e) =>
              LINKS[e.type] ? (
                <button key={e.type + e.id} onClick={() => navigate(LINKS[e.type](e.id))}>{e.label}</button>
              ) : (
                <span className="chip" key={e.type + e.id}>{e.label}</span>
              ),
            )}
          </div>

          {isEmail ? (
            <div className="nba-draft">
              <div className="nba-top">
                <b style={{ fontSize: 11 }}>Email draft</b>
                {rec.draft ? (
                  <span className={'nba-tag ' + (rec.draft.saved ? 'notsent' : '')}>{rec.draft.deliveryLabel}</span>
                ) : null}
              </div>
              {busy === 'draft' && !rec.draft ? <div className="crm-sub" style={{ marginTop: 8 }}>Writing a draft from their record…</div> : null}
              {rec.draft ? (
                <>
                  <div className="crm-field">
                    <label htmlFor="nba-subject">Subject</label>
                    <input id="nba-subject" value={draft.subject} maxLength={120} disabled={decided} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} />
                  </div>
                  <div className="crm-field">
                    <label htmlFor="nba-body">Message</label>
                    <textarea id="nba-body" value={draft.body} maxLength={1200} disabled={decided} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
                  </div>
                  <div className="nba-note">
                    Version {rec.draft.version} · written by {rec.draft.author}
                    {rec.draft.instruction ? ` · you asked for: ${rec.draft.instruction}` : ''}. It only uses facts from their record and your approved knowledge.
                  </div>
                  {note ? <div className="nba-note">{note}</div> : null}
                  {shownWarnings.length ? (
                    <div className="nba-warn" role="alert">
                      <b>Check before approving.</b> This says things no record supports:
                      <ul>
                        {shownWarnings.map((w) => (
                          <li key={w}>{w}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {!decided ? (
                    <div className="nba-regen">
                      <input value={instruction} maxLength={200} placeholder="Ask for changes, e.g. shorter or more formal" aria-label="Instruction for the next version" onChange={(e) => setInstruction(e.target.value)} />
                      <button className="btn small" disabled={!!busy} onClick={() => writeDraft(rec, instruction)}>
                        <Icon name="refresh" /> Regenerate
                      </button>
                    </div>
                  ) : null}
                </>
              ) : null}
            </div>
          ) : null}

          {task && !isEmail ? (
            <div className="nba-draft">
              <b style={{ fontSize: 11 }}>{rec.action === 'schedule_reminder' ? 'Reminder to create' : 'Task to create'}</b>
              <div className="crm-field">
                <label htmlFor="nba-title">Title</label>
                <input id="nba-title" value={task.title} maxLength={160} disabled={decided} onChange={(e) => setTask({ ...task, title: e.target.value })} />
              </div>
              <div className="crm-field">
                <label htmlFor="nba-desc">Details</label>
                <textarea id="nba-desc" style={{ height: 70 }} value={task.description} maxLength={4000} disabled={decided} onChange={(e) => setTask({ ...task, description: e.target.value })} />
              </div>
              <div className="crm-grid">
                <div className="crm-field">
                  <label htmlFor="nba-prio">Priority</label>
                  <select id="nba-prio" value={task.priority} disabled={decided} onChange={(e) => setTask({ ...task, priority: e.target.value })}>
                    {['low', 'medium', 'high', 'urgent'].map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </select>
                </div>
                <div className="crm-field">
                  <label htmlFor="nba-due">Due</label>
                  <input id="nba-due" type="datetime-local" value={task.dueAt} disabled={decided} onChange={(e) => setTask({ ...task, dueAt: e.target.value })} />
                </div>
              </div>
            </div>
          ) : null}

          {rec.id && !decided ? (
            <div className="nba-actions">
              <button className="btn primary small" disabled={!!busy || edited || taskEdited || (isEmail && !rec.draft)} onClick={() => approve(false)} title={edited || taskEdited ? 'Save your edits first' : ''}>
                <Icon name="check" /> {isEmail ? 'Approve & save draft' : rec.action === 'schedule_reminder' ? 'Approve & create reminder' : 'Approve & create task'}
              </button>
              {edited || taskEdited ? (
                <button className="btn small" disabled={!!busy} onClick={saveEdits}>
                  Save edits
                </button>
              ) : null}
              <button className="btn small danger" disabled={!!busy} onClick={reject}>
                <Icon name="close" /> Reject
              </button>
            </div>
          ) : null}
          {rec.id && !decided ? (
            <div className="nba-note">{isEmail ? 'Approving files this draft on the contact. Nexus does not send it: you send it yourself.' : 'Nothing is created until you approve.'}</div>
          ) : null}

          {decided ? (
            <div className="nba-note">
              {STATUS[rec.status]} {rec.decided ? `· ${rec.decidedBy}, ${rec.decided}` : ''}
              {rec.decisionNote ? ` · ${rec.decisionNote}` : ''}
              {rec.status === 'rejected' ? ' · Nothing was done.' : ''}
              {rec.result?.taskId ? ' · A team task was created.' : ''}
            </div>
          ) : null}
          {decided && rec.status === 'approved' && isEmail ? <div className="nba-sent-note"><b>Saved as a draft, not sent.</b> It is on this contact’s timeline. Nexus has not emailed anyone and the contact’s “last contacted” date is unchanged.</div> : null}

          <div className="nba-actions" style={{ marginTop: 8 }}>
            <button className="link-btn" onClick={() => load()} disabled={!!busy}>
              Refresh suggestion
            </button>
          </div>
        </>
      ) : null}

      {saved.length ? (
        <div style={{ marginTop: 10 }}>
          <div className="crm-sub" style={{ fontWeight: 700 }}>SAVED DRAFTS · NOT SENT</div>
          {saved.slice(0, 3).map((d) => (
            <div className="nba-saved" key={d.id}>
              <b>{d.subject}</b>
              <p>{d.body}</p>
              <small>
                {d.deliveryLabel} · v{d.version} by {d.author} · {d.created}
              </small>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  )
}
