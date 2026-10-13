import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'

const changed = () => window.dispatchEvent(new Event('nexus:changed'))

function Toggle({ on, onChange, label }) {
  return (
    <span
      role="switch"
      aria-checked={on}
      aria-label={label}
      tabIndex={0}
      className={'toggle ' + (on ? 'on' : '')}
      onClick={onChange}
      onKeyDown={(e) => (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), onChange())}
    />
  )
}

// The editable half of a contact: details, switches and notes. Everything saves to the same endpoints the old side panel used.
export default function ContactEditor({ c, stages, onDeleted }) {
  const toast = useToast()
  const [edits, setEdits] = useState({})
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const id = c.id
  const val = (k) => (k in edits ? edits[k] : c[k])
  const set = (k) => (e) => setEdits({ ...edits, [k]: e.target.value })
  const flip = (k) => () => setEdits({ ...edits, [k]: !val(k) })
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
      onDeleted()
    } catch (e) {
      toast(e.message)
    }
  }

  const text = (key, label, extra = {}) => (
    <div className="crm-field">
      <label htmlFor={'c-' + key}>{label}</label>
      <input id={'c-' + key} value={val(key) ?? ''} onChange={set(key)} {...extra} />
    </div>
  )

  return (
    <div className="c360-two">
      <section className="card pad">
        <div className="section-heading">
          <div>
            <h2>Details</h2>
            <p>Changes apply to every agent and workflow that uses this contact.</p>
          </div>
        </div>
        <div className="crm-grid">
          {text('name', 'Name', { maxLength: 80 })}
          {text('company', 'Company', { maxLength: 80 })}
          {text('email', 'Email', { maxLength: 120 })}
          {text('phone', 'Phone', { maxLength: 40 })}
          <div className="crm-field">
            <label htmlFor="c-stage">Stage</label>
            <select id="c-stage" value={val('stage')} onChange={set('stage')}>
              {stages.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </div>
          {text('owner', 'Owner', { maxLength: 60 })}
          {text('plan', 'Plan', { maxLength: 40, placeholder: 'e.g. Growth' })}
          <div className="crm-field">
            <label htmlFor="c-price">Annual price (₹)</label>
            <input id="c-price" type="number" min="0" value={val('annualPrice') ?? ''} onChange={set('annualPrice')} />
          </div>
          <div className="crm-field wide">
            <div className="config-toggle">
              <span>
                Receives marketing emails
                <span className="config-help" style={{ display: 'block' }}>Turn off if they unsubscribed. They are never included in a campaign.</span>
              </span>
              <Toggle on={!val('marketingOptOut')} onChange={flip('marketingOptOut')} label="Receives marketing emails" />
            </div>
          </div>
          <div className="crm-field wide">
            <div className="config-toggle">
              <span>
                Active conversation
                <span className="config-help" style={{ display: 'block' }}>Someone is already talking to them. Follow-up campaigns skip these contacts.</span>
              </span>
              <Toggle on={!!val('activeConversation')} onChange={flip('activeConversation')} label="Active conversation" />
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
            <Icon name="trash" /> Delete contact
          </button>
        </div>
      </section>

      <section className="card pad">
        <div className="section-heading">
          <div>
            <h2>Notes</h2>
            <p>Visible to everyone on the team.</p>
          </div>
        </div>
        <div className="crm-field">
          <textarea value={note} maxLength={1000} style={{ height: 76 }} onChange={(e) => setNote(e.target.value)} placeholder="Add a note for your team…" aria-label="New note" />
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
          <div className="crm-sub" style={{ marginTop: 10 }}>No notes yet.</div>
        )}
      </section>
    </div>
  )
}
