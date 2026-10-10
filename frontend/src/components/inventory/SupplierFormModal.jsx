import { useEffect, useState } from 'react'
import { useToast } from '../../context/toast'

const BLANK = {
  name: '', contactName: '', email: '', phone: '', address: '',
  leadTimeDays: 7, paymentTerms: 'Net 30', status: 'active', notes: '',
}

export default function SupplierFormModal({ supplier, onClose, onSave }) {
  const toast = useToast()
  const editing = Boolean(supplier)
  const [f, setF] = useState(BLANK)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (supplier) {
      setF({
        name: supplier.name || '',
        contactName: supplier.contactName || '',
        email: supplier.email || '',
        phone: supplier.phone || '',
        address: supplier.address || '',
        leadTimeDays: supplier.leadTimeDays ?? 7,
        paymentTerms: supplier.paymentTerms || 'Net 30',
        status: supplier.status || 'active',
        notes: supplier.notes || '',
      })
    }
  }, [supplier])

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  const set = (k) => (e) => setF((prev) => ({ ...prev, [k]: e.target.value }))

  async function submit() {
    if (!f.name.trim()) return toast('Supplier name is required.')
    setBusy(true)
    try {
      await onSave({
        name: f.name.trim(),
        contactName: f.contactName.trim(),
        email: f.email.trim(),
        phone: f.phone.trim(),
        address: f.address.trim(),
        leadTimeDays: Number(f.leadTimeDays) || 0,
        paymentTerms: f.paymentTerms,
        status: f.status,
        notes: f.notes.trim(),
      })
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" style={{ width: 'min(560px,100%)' }}>
        <h2>{editing ? `Edit ${supplier.name}` : 'Add a supplier'}</h2>
        <div className="inv-grid" style={{ marginTop: 14 }}>
          <div className="inv-field wide">
            <label htmlFor="s-name">Name *</label>
            <input id="s-name" value={f.name} maxLength={120} onChange={set('name')} autoFocus={!editing} />
          </div>
          <div className="inv-field">
            <label htmlFor="s-contact">Contact name</label>
            <input id="s-contact" value={f.contactName} maxLength={120} onChange={set('contactName')} />
          </div>
          <div className="inv-field">
            <label htmlFor="s-email">Email</label>
            <input id="s-email" type="email" value={f.email} maxLength={160} onChange={set('email')} />
          </div>
          <div className="inv-field">
            <label htmlFor="s-phone">Phone</label>
            <input id="s-phone" value={f.phone} maxLength={40} onChange={set('phone')} />
          </div>
          <div className="inv-field">
            <label htmlFor="s-lead">Lead time (days)</label>
            <input id="s-lead" type="number" min="0" value={f.leadTimeDays} onChange={set('leadTimeDays')} />
          </div>
          <div className="inv-field">
            <label htmlFor="s-terms">Payment terms</label>
            <select id="s-terms" value={f.paymentTerms} onChange={set('paymentTerms')}>
              <option>Net 15</option>
              <option>Net 30</option>
              <option>Net 45</option>
              <option>Net 60</option>
              <option>Prepaid</option>
            </select>
          </div>
          <div className="inv-field">
            <label htmlFor="s-status">Status</label>
            <select id="s-status" value={f.status} onChange={set('status')}>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </select>
          </div>
          <div className="inv-field wide">
            <label htmlFor="s-address">Address</label>
            <input id="s-address" value={f.address} maxLength={200} onChange={set('address')} />
          </div>
          <div className="inv-field wide">
            <label htmlFor="s-notes">Notes</label>
            <textarea id="s-notes" rows={2} value={f.notes} maxLength={300} onChange={set('notes')} />
          </div>
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy} onClick={submit}>{editing ? 'Save changes' : 'Add supplier'}</button>
        </div>
      </section>
    </div>
  )
}
