import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import Badge from '../ui/Badge'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import NextAction from './NextAction'
import StageTag from './StageTag'
import { initials, money } from './crmFormat'

const KIND_ICON = { note: 'file', email: 'mail', inquiry: 'spark', stage: 'arrow', created: 'plus', webinar: 'calendar', draft: 'mail', task: 'tasks' }
const changed = () => window.dispatchEvent(new Event('nexus:changed'))

export default function ContactPanel({ id, stages, onClose }) {
  const toast = useToast()
  const navigate = useNavigate()
  const { data: c, error } = useApi('/api/crm/contacts/' + id)
  const [edits, setEdits] = useState({})
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  const close = useCallback(() => {
    if (note.trim() && !window.confirm('You have a note that is not saved yet. Close without saving it?')) return
    onClose()
  }, [note, onClose])

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && close()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [close])

  const val = (k) => (k in edits ? edits[k] : c?.[k])
  const set = (k) => (e) => setEdits({ ...edits, [k]: e.target.value })
  const dirty = Object.keys(edits).length > 0

  async function save() {
    setBusy(true)
    try {
      const body = { ...edits }
      if ('annualPrice' in body) body.annualPrice = body.annualPrice === '' ? null : Number(body.annualPrice)
      await api('/api/crm/contacts/' + id, { method: 'PUT', body: JSON.stringify(body) })
      setEdits({})
      changed()
      toast('Contact saved.')
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function addNote() {
    try {
      await api(`/api/crm/contacts/${id}/notes`, { method: 'POST', body: JSON.stringify({ body: note }) })
      setNote('')
      changed()
      toast('Note saved.')
    } catch (e) {
      toast(e.message)
    }
  }

  async function removeNote(noteId) {
    if (!window.confirm('Delete this note?')) return
    try {
      await api(`/api/crm/contacts/${id}/notes/${noteId}`, { method: 'DELETE' })
      toast('Note deleted.')
      changed()
    } catch (e) {
      toast(e.message)
    }
  }

  async function remove() {
    if (!window.confirm(`Delete ${c.name}? Their notes and history are deleted too.`)) return
    try {
      await api('/api/crm/contacts/' + id, { method: 'DELETE' })
      toast('Contact deleted.')
      changed()
      onClose()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <div className="crm-backdrop" onClick={close} />
      <aside className="crm-panel" role="dialog" aria-modal="true" aria-label="Contact details">
        {error ? (
          <div style={{ padding: 24, color: '#b42318' }}>Couldn’t load this contact: {error}</div>
        ) : !c ? (
          <div style={{ padding: 24, color: '#9097a5' }}>Loading…</div>
        ) : (
          <>
            <div className="crm-panel-head">
              <span className="crm-av" style={{ width: 40, height: 40, fontSize: 13 }}>{initials(c.name)}</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <h2>{c.name}</h2>
                <div className="crm-sub" style={{ marginTop: 3 }}>
                  {c.company} · <StageTag stage={c.stage} />
                </div>
                <div className="crm-sub" style={{ marginTop: 5 }}>
                  Added {c.created} · Last contacted {c.lastContacted}
                  {c.isSample ? ' · Sample data' : c.source ? ' · ' + c.source : ''}
                </div>
              </div>
              <button className="icon-btn" onClick={close} aria-label="Close">
                <Icon name="close" />
              </button>
            </div>

            <div className="crm-panel-body">
              <NextAction contactId={id} />

              <section>
                <h3>DETAILS</h3>
                <div className="crm-grid">
                  <div className="crm-field">
                    <label htmlFor="c-name">Name</label>
                    <input id="c-name" value={val('name')} maxLength={80} onChange={set('name')} />
                  </div>
                  <div className="crm-field">
                    <label htmlFor="c-company">Company</label>
                    <input id="c-company" value={val('company')} maxLength={80} onChange={set('company')} />
                  </div>
                  <div className="crm-field">
                    <label htmlFor="c-email">Email</label>
                    <input id="c-email" value={val('email')} maxLength={120} onChange={set('email')} />
                  </div>
                  <div className="crm-field">
                    <label htmlFor="c-phone">Phone</label>
                    <input id="c-phone" value={val('phone')} maxLength={40} onChange={set('phone')} />
                  </div>
                  <div className="crm-field">
                    <label htmlFor="c-stage">Stage</label>
                    <select id="c-stage" value={val('stage')} onChange={set('stage')}>
                      {stages.map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                  </div>
                  <div className="crm-field">
                    <label htmlFor="c-owner">Owner</label>
                    <input id="c-owner" value={val('owner')} maxLength={60} onChange={set('owner')} />
                  </div>
                  <div className="crm-field">
                    <label htmlFor="c-plan">Plan</label>
                    <input id="c-plan" value={val('plan')} maxLength={40} onChange={set('plan')} placeholder="e.g. Growth" />
                  </div>
                  <div className="crm-field">
                    <label htmlFor="c-price">Annual price (₹)</label>
                    <input id="c-price" type="number" min="0" value={val('annualPrice') ?? ''} onChange={set('annualPrice')} />
                  </div>
                  <div className="crm-field wide">
                    <div className="config-toggle">
                      <span>
                        Receives marketing emails
                        <span className="config-help" style={{ display: 'block' }}>
                          Turn off if they unsubscribed. They are never included in a campaign.
                        </span>
                      </span>
                      <span
                        role="switch"
                        aria-checked={!val('marketingOptOut')}
                        tabIndex={0}
                        className={'toggle ' + (val('marketingOptOut') ? '' : 'on')}
                        onClick={() => setEdits({ ...edits, marketingOptOut: !val('marketingOptOut') })}
                        onKeyDown={(e) => (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), setEdits({ ...edits, marketingOptOut: !val('marketingOptOut') }))}
                      />
                    </div>
                  </div>
                  <div className="crm-field wide">
                    <div className="config-toggle">
                      <span>
                        Active conversation
                        <span className="config-help" style={{ display: 'block' }}>
                          Someone is already talking to them. Follow-up campaigns skip these contacts.
                        </span>
                      </span>
                      <span
                        role="switch"
                        aria-checked={!!val('activeConversation')}
                        tabIndex={0}
                        className={'toggle ' + (val('activeConversation') ? 'on' : '')}
                        onClick={() => setEdits({ ...edits, activeConversation: !val('activeConversation') })}
                        onKeyDown={(e) => (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), setEdits({ ...edits, activeConversation: !val('activeConversation') }))}
                      />
                    </div>
                  </div>
                </div>
                <div className="crm-save">
                  <button className="btn primary small" disabled={!dirty || busy} onClick={save}>
                    <Icon name="check" /> Save changes
                  </button>
                  {dirty ? (
                    <button className="btn small" onClick={() => setEdits({})}>
                      Discard
                    </button>
                  ) : null}
                  <span style={{ flex: 1 }} />
                  <button className="btn small danger" onClick={remove}>
                    <Icon name="trash" /> Delete
                  </button>
                </div>
              </section>

              {c.annualPrice != null ? (
                <section>
                  <h3>ACCOUNT</h3>
                  <div className="crm-sub" style={{ fontSize: 11 }}>
                    {c.plan || 'No plan name'} · {money(c.annualPrice)} per year
                  </div>
                </section>
              ) : null}

              <section>
                <h3>NOTES</h3>
                <div className="crm-field">
                  <textarea value={note} maxLength={1000} style={{ height: 62 }} onChange={(e) => setNote(e.target.value)} placeholder="Add a note for your team…" aria-label="New note" />
                </div>
                <div className="crm-save">
                  <button className="btn small" disabled={!note.trim()} onClick={addNote}>
                    <Icon name="plus" /> Add note
                  </button>
                  {note.trim() ? <span className="crm-sub">Not saved yet. Press “Add note”.</span> : null}
                </div>
                {c.notes?.length ? (
                  <div className="crm-notes" aria-label="Saved notes">
                    {c.notes.map((n) => (
                      <div className="crm-note" key={n.id}>
                        <p>{n.body}</p>
                        <small>
                          {n.author} · {n.when}
                          <button className="link-btn" onClick={() => removeNote(n.id)} aria-label="Delete this note">
                            Delete
                          </button>
                        </small>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="crm-sub" style={{ marginTop: 8 }}>No notes yet. What you write here stays on this contact for everyone on the team.</div>
                )}
              </section>

              {c.orders?.length ? (
                <section>
                  <h3>ORDERS · {money(c.orders.filter((o) => o.payment === 'Paid').reduce((a, o) => a + o.total, 0))} PAID</h3>
                  {c.orders.map((o) => (
                    <div className="crm-task" key={o.number} onClick={() => navigate('/orders?order=' + o.number)}>
                      <span>
                        {o.number} · {money(o.total)}
                        <span className="crm-sub" style={{ display: 'block' }}>{o.date} · {o.status} · {o.payment}</span>
                      </span>
                      <Badge status={o.payment === 'Paid' ? 'Paid' : o.payment === 'Refunded' ? 'Cancelled' : 'Pending'} />
                    </div>
                  ))}
                </section>
              ) : null}

              {c.conversations?.length ? (
                <section>
                  <h3>CONVERSATIONS</h3>
                  {c.conversations.map((v) => (
                    <div className="crm-task" key={v.id} onClick={() => navigate('/inbox?c=' + v.id)}>
                      <span>
                        {v.channelLabel} · {v.intentLabel}
                        <span className="crm-sub" style={{ display: 'block' }}>{v.preview} · {v.lastActivity}</span>
                      </span>
                      <Badge status={v.status === 'pending' ? 'Pending' : v.status === 'resolved' ? 'Completed' : 'In Progress'} />
                    </div>
                  ))}
                </section>
              ) : null}

              {c.tasks.length ? (
                <section>
                  <h3>RELATED TASKS &amp; WORKFLOW RUNS</h3>
                  {c.tasks.map((t) => (
                    <div className="crm-task" key={t.id} onClick={() => navigate('/command?task=' + t.id)}>
                      <span>{t.name}</span>
                      <Badge status={t.status} />
                    </div>
                  ))}
                </section>
              ) : null}

              {c.teamTasks?.length ? (
                <section>
                  <h3>FOLLOW-UP TASKS</h3>
                  {c.teamTasks.map((task) => (
                    <div className="crm-task" key={task.id} onClick={() => navigate('/team?task=' + task.id)}>
                      <span>{task.title}<span className="crm-sub" style={{ display: 'block' }}>{task.assignee ? `Assigned to ${task.assignee}` : 'Unassigned'}{task.dueAt ? ` · Due ${new Date(task.dueAt).toLocaleDateString()}` : ''}</span></span>
                      <Badge status={task.status} />
                    </div>
                  ))}
                </section>
              ) : null}

              <section>
                <h3>TIMELINE</h3>
                <div className="crm-tl">
                  {c.activities.length === 0 ? <div className="crm-sub">Nothing has happened yet.</div> : null}
                  {c.activities.map((a) => (
                    <div className="crm-ev" key={a.id}>
                      <i className={a.kind}>
                        <Icon name={KIND_ICON[a.kind] || 'spark'} />
                      </i>
                      <p>
                        {a.summary}
                        {a.kind === 'draft' ? <span className="nba-tag notsent">Draft · not sent</span> : null}
                      </p>
                      <small>
                        {a.author} · {a.ago}
                        {a.taskId ? (
                          <button className="link-btn" onClick={() => navigate('/command?task=' + a.taskId)}>
                            View run
                          </button>
                        ) : null}
                      </small>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          </>
        )}
      </aside>
    </>
  )
}
