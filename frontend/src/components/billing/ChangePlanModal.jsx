import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useToast } from '../../context/toast'
import { refreshBilling, inr } from './billingFormat'

export default function ChangePlanModal({ plan, interval, planName, onAddCard, onClose }) {
  const toast = useToast()
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let live = true
    api('/api/billing/preview', { method: 'POST', body: JSON.stringify({ plan, interval }) })
      .then((p) => live && setPreview(p))
      .catch((e) => live && setError(e.message))
    return () => {
      live = false
    }
  }, [plan, interval])

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  async function confirm() {
    setBusy(true)
    try {
      const r = await api('/api/billing/subscribe', { method: 'POST', body: JSON.stringify({ plan, interval }) })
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
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="cp-title">
        <h2 id="cp-title">
          {plan === 'free' ? 'Cancel your plan' : `Switch to ${planName} (${interval === 'month' ? 'monthly' : 'yearly'})`}
        </h2>
        {error ? <p style={{ color: '#b42318' }}>{error}</p> : !preview ? <p>Working out the details…</p> : (
          <>
            <p>{preview.message}</p>
            {preview.lines.length ? (
              <div className="bill-lines">
                {preview.lines.map((l, i) => (
                  <div className="bill-line" key={i}>
                    <span>{l.description}</span>
                    <span>{l.amountCents < 0 ? '−' + inr(-l.amountCents) : inr(l.amountCents)}</span>
                  </div>
                ))}
                <div className="bill-line total">
                  <span>Due today</span>
                  <span>{inr(preview.amount)}</span>
                </div>
              </div>
            ) : null}
            {preview.needsCard ? <div className="bill-banner amber">You need a payment method first. Add a test card, then come back.</div> : null}
          </>
        )}
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Not now
          </button>
          {preview?.needsCard ? (
            <button className="btn primary" onClick={() => (onClose(), onAddCard())}>
              Add payment method
            </button>
          ) : (
            <button className={'btn ' + (plan === 'free' ? 'danger' : 'primary')} disabled={busy || !preview} onClick={confirm}>
              {plan === 'free' ? 'Cancel at period end' : preview?.kind === 'trial' ? 'Start free trial' : 'Confirm'}
            </button>
          )}
        </div>
      </section>
    </div>
  )
}
