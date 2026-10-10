import { useState } from 'react'
import { api } from '../../api'
import Badge from '../ui/Badge'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { REG_LABEL } from './webinarFormat'

const refresh = () => window.dispatchEvent(new Event('nexus:changed'))

function AddModal({ webinarId, onClose }) {
  const toast = useToast()
  const [f, setF] = useState({ name: '', email: '', company: '' })
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  async function add() {
    setBusy(true)
    try {
      const r = await api(`/api/webinars/${webinarId}/registrants`, { method: 'POST', body: JSON.stringify(f) })
      toast(r.outcome === 'waitlisted' ? 'The webinar is full, so they were added to the waitlist.' : r.outcome === 'already' ? 'They were already registered.' : 'Registered. A confirmation email was sent (demo mode).')
      refresh()
      onClose()
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="wb-add-title">
        <h2 id="wb-add-title">Add a registrant</h2>
        <p>They get the same confirmation email as anyone who signs up on the page, and are added to your CRM.</p>
        <div className="wb-two">
          <div className="wb-field">
            <label htmlFor="ar-n">NAME *</label>
            <input id="ar-n" value={f.name} maxLength={80} onChange={set('name')} autoFocus />
          </div>
          <div className="wb-field">
            <label htmlFor="ar-c">COMPANY</label>
            <input id="ar-c" value={f.company} maxLength={80} onChange={set('company')} />
          </div>
        </div>
        <div className="wb-field">
          <label htmlFor="ar-e">EMAIL *</label>
          <input id="ar-e" value={f.email} maxLength={120} onChange={set('email')} />
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !f.name.trim() || !f.email.trim()} onClick={add}>
            Register them
          </button>
        </div>
      </section>
    </div>
  )
}

export default function RegistrantsPanel({ webinar }) {
  const toast = useToast()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [adding, setAdding] = useState(false)
  const q = new URLSearchParams()
  if (search.trim()) q.set('q', search.trim())
  if (status) q.set('status', status)
  const { data, loading } = useApi(`/api/webinars/${webinar.id}/registrants?${q}`, { until: () => false, intervalMs: 5000 })
  const rows = data?.registrants ?? []
  const open = ['scheduled', 'live'].includes(webinar.status)
  const canMark = ['live', 'completed'].includes(webinar.status)

  async function mark(r, next, minutes) {
    try {
      await api(`/api/webinars/${webinar.id}/registrants/${r.id}`, { method: 'PUT', body: JSON.stringify({ status: next, minutes }) })
      refresh()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <section className="card wb-sec">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <div>
          <h2>Registrants</h2>
          <p>Everyone who signed up, with their status. Marking attendance is how follow-up emails know who to thank.</p>
        </div>
        {open ? (
          <button className="btn small" onClick={() => setAdding(true)}>
            <Icon name="plus" /> Add registrant
          </button>
        ) : null}
      </div>
      <div style={{ display: 'flex', gap: 10, marginBottom: 10, flexWrap: 'wrap' }}>
        <label className="filter-search" style={{ flex: 1, minWidth: 180, maxWidth: 320 }}>
          <Icon name="search" size={14} />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, email, company…" aria-label="Search registrants" />
        </label>
        <select className="select" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {Object.entries(REG_LABEL).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      </div>
      {rows.length === 0 ? (
        <div style={{ color: '#9097a5', fontSize: 11, padding: '16px 0' }}>
          {loading ? 'Loading…' : search || status ? 'Nobody matches those filters.' : open ? 'Nobody has registered yet. Share the registration link above.' : 'Nobody registered.'}
        </div>
      ) : (
        <>
          <div className="wb-reg head">
            <span>PERSON</span>
            <span>STATUS</span>
            <span className="hide-sm">SOURCE</span>
            <span className="hide-sm">REGISTERED</span>
            <span />
          </div>
          {rows.map((r) => (
            <div className="wb-reg" key={r.id}>
              <span style={{ minWidth: 0 }}>
                <b style={{ color: 'var(--ink)' }}>{r.name}</b>
                <div className="wb-sub">
                  {r.email}
                  {r.company ? ' · ' + r.company : ''}
                </div>
                {r.question ? <div className="q">“{r.question}”</div> : null}
              </span>
              <span>
                <Badge status={REG_LABEL[r.status]} />
                {r.minutesAttended ? <div className="wb-sub">{r.minutesAttended} min</div> : null}
              </span>
              <span className="wb-sub hide-sm" style={{ marginTop: 0 }}>{r.source}</span>
              <span className="wb-sub hide-sm" style={{ marginTop: 0 }}>{r.registered}</span>
              <span className="wb-mini">
                {canMark && ['registered', 'no_show'].includes(r.status) ? <button className="btn" onClick={() => mark(r, 'attended')}>Attended</button> : null}
                {canMark && ['registered', 'attended'].includes(r.status) ? <button className="btn" onClick={() => mark(r, 'no_show')}>No-show</button> : null}
                {open && ['registered', 'waitlisted'].includes(r.status) ? <button className="btn danger" onClick={() => mark(r, 'cancelled')}>Remove</button> : null}
              </span>
            </div>
          ))}
        </>
      )}
      {adding ? <AddModal webinarId={webinar.id} onClose={() => setAdding(false)} /> : null}
    </section>
  )
}
