import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useToast } from '../../context/toast'
import { EXAMPLES } from './inboxFormat'

const EMPTY = { channel: 'email', from: '', name: '', company: '', subject: '', message: '' }
const FROM_LABEL = { email: 'Email address', whatsapp: 'Phone number', webchat: 'Visitor id or email', instagram: 'Handle', messenger: 'Handle' }

export default function SimulateModal({ channels, onClose, onSent }) {
  const toast = useToast()
  const [f, setF] = useState(EMPTY)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && !busy && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose, busy])

  async function send() {
    setBusy(true)
    try {
      const r = await api('/api/inbox/simulate', { method: 'POST', body: JSON.stringify(f) })
      toast(r.newConversation ? 'New conversation received.' : 'Added to the existing thread.')
      onSent(r.conversationId)
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="ib-sim-title">
        <h2 id="ib-sim-title">Try an incoming message</h2>
        <p>Real channels send messages to your inbox webhook. This form sends one the same way, so you can see matching, triage and replies without connecting anything.</p>
        <div className="ib-examples">
          {EXAMPLES.map((x) => (
            <button key={x.label} type="button" className="suggest-chip" onClick={() => setF({ ...EMPTY, ...x })}>
              {x.label}
            </button>
          ))}
        </div>
        <div className="wb-two">
          <div className="wb-field">
            <label htmlFor="ib-ch">CHANNEL</label>
            <select id="ib-ch" value={f.channel} onChange={set('channel')}>
              {channels.map((c) => (
                <option key={c.id} value={c.id} disabled={c.paused}>
                  {c.label}{c.paused ? ' (paused)' : ''}
                </option>
              ))}
            </select>
          </div>
          <div className="wb-field">
            <label htmlFor="ib-from">{FROM_LABEL[f.channel].toUpperCase()}</label>
            <input id="ib-from" value={f.from} maxLength={120} onChange={set('from')} />
          </div>
          <div className="wb-field">
            <label htmlFor="ib-name">NAME</label>
            <input id="ib-name" value={f.name} maxLength={80} onChange={set('name')} />
          </div>
          <div className="wb-field">
            <label htmlFor="ib-co">COMPANY (used if a lead is created)</label>
            <input id="ib-co" value={f.company} maxLength={80} onChange={set('company')} />
          </div>
        </div>
        {f.channel === 'email' ? (
          <div className="wb-field">
            <label htmlFor="ib-sub">SUBJECT</label>
            <input id="ib-sub" value={f.subject} maxLength={150} onChange={set('subject')} />
          </div>
        ) : null}
        <div className="wb-field">
          <label htmlFor="ib-msg">MESSAGE</label>
          <textarea id="ib-msg" value={f.message} maxLength={4000} onChange={set('message')} />
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button className="btn primary" onClick={send} disabled={busy || !f.from.trim() || !f.message.trim()}>
            {busy ? 'Sending…' : 'Send to inbox'}
          </button>
        </div>
      </section>
    </div>
  )
}
