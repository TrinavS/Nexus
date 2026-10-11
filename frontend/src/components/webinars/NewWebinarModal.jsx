import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useToast } from '../../context/toast'
import { useMe } from '../../hooks/useMe'
import { defaultStart } from './webinarFormat'

export default function NewWebinarModal({ attendeeCap, onClose, onCreated }) {
  const toast = useToast()
  const me = useMe()
  const [f, setF] = useState({ title: '', startAt: defaultStart(), durationMin: 45, capacity: Math.min(100, attendeeCap || 100), host: '' })
  const [ai, setAi] = useState(true)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && !busy && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose, busy])

  async function create() {
    setBusy(true)
    try {
      const body = { ...f, durationMin: Number(f.durationMin), capacity: Number(f.capacity), host: f.host.trim() || me.name, ai }
      const w = await api('/api/webinars/', { method: 'POST', body: JSON.stringify(body) })
      toast(w.draftedBy ? `Draft created. The description and agenda were written by ${w.draftedBy}.` : 'Draft created.')
      onCreated(w)
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="wb-new-title">
        <h2 id="wb-new-title">New webinar</h2>
        <p>Start with a title and a time. You can edit everything, and nothing is public until you publish it.</p>
        <div className="wb-field" style={{ marginTop: 0 }}>
          <label htmlFor="wb-t">TITLE</label>
          <input id="wb-t" value={f.title} maxLength={120} onChange={set('title')} placeholder="e.g. Getting started with reporting" autoFocus />
        </div>
        <div className="wb-two">
          <div className="wb-field">
            <label htmlFor="wb-s">STARTS</label>
            <input id="wb-s" type="datetime-local" value={f.startAt} onChange={set('startAt')} />
          </div>
          <div className="wb-field">
            <label htmlFor="wb-d">LENGTH</label>
            <select id="wb-d" value={f.durationMin} onChange={set('durationMin')}>
              {[30, 45, 60, 90, 120].map((m) => (
                <option key={m} value={m}>
                  {m} minutes
                </option>
              ))}
            </select>
          </div>
          <div className="wb-field">
            <label htmlFor="wb-c">SEATS</label>
            <input id="wb-c" type="number" min="1" max={attendeeCap || undefined} value={f.capacity} onChange={set('capacity')} />
            {attendeeCap ? <div className="wb-help">Your plan allows up to {attendeeCap.toLocaleString()}. When it fills up, people join a waitlist.</div> : null}
          </div>
          <div className="wb-field">
            <label htmlFor="wb-h">HOST</label>
            <input id="wb-h" value={f.host} maxLength={80} onChange={set('host')} placeholder={me.name} />
          </div>
        </div>
        <label className="config-toggle" style={{ marginTop: 16, cursor: 'pointer' }}>
          <span>Fill the description and agenda with a safe topic template (you can edit them)</span>
          <input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} />
        </label>
        <div className="modal-actions">
          <button className="btn" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !f.title.trim()} onClick={create}>
            {busy ? (ai ? 'Preparing safe template…' : 'Creating…') : 'Create draft'}
          </button>
        </div>
      </section>
    </div>
  )
}
