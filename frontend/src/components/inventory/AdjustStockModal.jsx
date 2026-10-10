import { useEffect, useState } from 'react'
import { useToast } from '../../context/toast'

const REASONS = [
  ['manual adjustment', 'Manual adjustment'],
  ['received', 'Stock received'],
  ['sold', 'Sold / fulfilled'],
  ['damaged', 'Damaged / write-off'],
  ['returned', 'Customer return'],
  ['stocktake', 'Stocktake correction'],
]

export default function AdjustStockModal({ product, onClose, onSave }) {
  const toast = useToast()
  const [mode, setMode] = useState('add')
  const [qty, setQty] = useState('')
  const [reason, setReason] = useState('manual adjustment')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  const n = Number(qty) || 0
  const delta = mode === 'add' ? n : mode === 'set' ? n - product.quantityOnHand : -n
  const resulting = product.quantityOnHand + delta
  const invalid = !qty.trim() || resulting < 0 || (mode !== 'set' && n <= 0)

  async function submit() {
    if (invalid) return
    setBusy(true)
    try {
      await onSave({ delta, reason: mode === 'set' ? 'stocktake' : reason, referenceType: '', referenceId: null, unitCost: product.unitCost })
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="inv-adj-title" style={{ width: 'min(440px,100%)' }}>
        <h2 id="inv-adj-title">Adjust stock</h2>
        <p>
          {product.name} · <code>{product.sku}</code> — currently {product.quantityOnHand} on hand, {product.quantityReserved} reserved.
        </p>

        <div className="inv-seg" style={{ margin: '12px 0' }}>
          <button className={mode === 'add' ? 'on' : ''} onClick={() => setMode('add')}>Receive</button>
          <button className={mode === 'remove' ? 'on' : ''} onClick={() => setMode('remove')}>Remove</button>
          <button className={mode === 'set' ? 'on' : ''} onClick={() => setMode('set')}>Set count</button>
        </div>

        <div className="inv-grid">
          <div className="inv-field">
            <label htmlFor="a-qty">{mode === 'set' ? 'New on-hand count' : 'Quantity'}</label>
            <input id="a-qty" type="number" min="0" value={qty} onChange={(e) => setQty(e.target.value)} autoFocus />
          </div>
          {mode !== 'set' ? (
            <div className="inv-field">
              <label htmlFor="a-reason">Reason</label>
              <select id="a-reason" value={reason} onChange={(e) => setReason(e.target.value)}>
                {REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
          ) : null}
        </div>

        <p className="inv-hint" style={{ fontSize: 10.5, marginTop: 10 }}>
          On hand will change from <b>{product.quantityOnHand}</b> to{' '}
          <b style={{ color: resulting < 0 ? '#c0392b' : 'var(--ink)' }}>{resulting}</b>.
          {product.quantityReserved > 0 ? ` ${product.quantityReserved} of those are reserved.` : ''}
        </p>
        {resulting < 0 ? <span className="err">Result would be negative.</span> : null}

        <div className="modal-actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy || invalid} onClick={submit}>Apply</button>
        </div>
      </section>
    </div>
  )
}
