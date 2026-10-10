import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { refreshBilling } from './billingFormat'

export default function PaymentModal({ current, onClose }) {
  const toast = useToast()
  const { data } = useApi('/api/billing/test-cards')
  const [picked, setPicked] = useState(current?.cardId ?? 'visa_ok')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  async function save() {
    setBusy(true)
    try {
      const r = await api('/api/billing/payment-method', { method: 'POST', body: JSON.stringify({ cardId: picked }) })
      toast(r.message)
      refreshBilling()
      onClose()
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="pm-title">
        <h2 id="pm-title">Payment method</h2>
        <p>
          Billing runs in Stripe test mode: pick a test card to see how Nexus behaves when payments succeed or fail. No real card is used, and Nexus never
          sees a card number.
        </p>
        <div className="bill-cards" role="radiogroup" aria-label="Test card">
          {(data?.cards ?? []).map((c) => (
            <button key={c.id} role="radio" aria-checked={picked === c.id} className={'bill-opt' + (picked === c.id ? ' on' : '')} onClick={() => setPicked(c.id)}>
              <span className="brand">{c.brand.toUpperCase().slice(0, 4)}</span>
              <span>
                <b>{c.label}</b>
                <small>{c.hint}</small>
              </span>
            </button>
          ))}
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !data} onClick={save}>
            Use this card
          </button>
        </div>
      </section>
    </div>
  )
}
