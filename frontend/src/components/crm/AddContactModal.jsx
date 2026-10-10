import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useToast } from '../../context/toast'
import { useMe } from '../../hooks/useMe'

export default function AddContactModal({ stages, onClose, onCreated }) {
  const toast = useToast()
  const me = useMe()
  const [f, setF] = useState({ name: '', company: '', email: '', phone: '', stage: 'New lead', plan: '', annualPrice: '' })
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  async function create() {
    setBusy(true)
    try {
      const body = { ...f, owner: me.name, annualPrice: f.annualPrice === '' ? null : Number(f.annualPrice) }
      onCreated(await api('/api/crm/contacts', { method: 'POST', body: JSON.stringify(body) }))
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="crm-add-title">
        <h2 id="crm-add-title">Add a contact</h2>
        <p>New leads are picked up by agents the next time you ask them to follow up.</p>
        <div className="crm-grid">
          <div className="crm-field">
            <label htmlFor="a-name">Name *</label>
            <input id="a-name" value={f.name} maxLength={80} onChange={set('name')} autoFocus />
          </div>
          <div className="crm-field">
            <label htmlFor="a-company">Company *</label>
            <input id="a-company" value={f.company} maxLength={80} onChange={set('company')} />
          </div>
          <div className="crm-field">
            <label htmlFor="a-email">Email</label>
            <input id="a-email" value={f.email} maxLength={120} onChange={set('email')} />
          </div>
          <div className="crm-field">
            <label htmlFor="a-phone">Phone</label>
            <input id="a-phone" value={f.phone} maxLength={40} onChange={set('phone')} />
          </div>
          <div className="crm-field">
            <label htmlFor="a-stage">Stage</label>
            <select id="a-stage" value={f.stage} onChange={set('stage')}>
              {stages.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </div>
          <div className="crm-field">
            <label htmlFor="a-plan">Plan</label>
            <input id="a-plan" value={f.plan} maxLength={40} onChange={set('plan')} placeholder="Optional" />
          </div>
          <div className="crm-field">
            <label htmlFor="a-price">Annual price ($)</label>
            <input id="a-price" type="number" min="0" value={f.annualPrice} onChange={set('annualPrice')} placeholder="Optional" />
          </div>
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !f.name.trim() || !f.company.trim()} onClick={create}>
            Add contact
          </button>
        </div>
      </section>
    </div>
  )
}
