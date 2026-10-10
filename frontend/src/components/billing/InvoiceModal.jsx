import { useEffect } from 'react'
import Badge from '../ui/Badge'
import { useApi } from '../../hooks/useApi'
import { inr } from './billingFormat'

export default function InvoiceModal({ number, onClose }) {
  const { data: inv, error } = useApi('/api/billing/invoices/' + number)

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="inv-title">
        {error ? <p style={{ color: '#b42318' }}>{error}</p> : !inv ? <p>Loading…</p> : (
          <>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
              <h2 id="inv-title" style={{ margin: 0 }}>Invoice {inv.number}</h2>
              <Badge status={inv.status === 'paid' ? 'Paid' : 'Failed'} />
            </div>
            <p style={{ marginTop: 6 }}>
              {inv.plan} plan · {inv.period} · issued {inv.date}
              {inv.paidAt ? ` · paid ${inv.paidAt}` : ''}
            </p>
            <div className="bill-lines">
              {inv.lines.map((l, i) => (
                <div className="bill-line" key={i}>
                  <span>{l.description}</span>
                  <span>{l.amountCents < 0 ? '−' + inr(-l.amountCents) : inr(l.amountCents)}</span>
                </div>
              ))}
              <div className="bill-line total">
                <span>Total</span>
                <span>{inr(inv.amountCents)}</span>
              </div>
            </div>
            {inv.failureReason ? <div className="bill-banner red">{inv.failureReason} Update your payment method to pay this invoice.</div> : null}
          </>
        )}
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Close
          </button>
        </div>
      </section>
    </div>
  )
}
