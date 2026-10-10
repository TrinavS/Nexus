import { useEffect, useState } from 'react'
import LoadState from '../ui/LoadState'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { label } from './invFormat'

export default function ReceivePOModal({ poId, onClose, onSave }) {
  const toast = useToast()
  const { data: po, loading, error } = useApi(`/api/inventory/purchase-orders/${poId}`)
  const [qty, setQty] = useState({})
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  useEffect(() => {
    if (!po?.items) return
    const next = {}
    for (const i of po.items) next[i.productId] = String(Math.max(i.quantityOrdered - i.quantityReceived, 0))
    setQty(next)
  }, [po])

  async function submit() {
    const receipts = Object.entries(qty)
      .map(([productId, v]) => ({ productId: Number(productId), quantity: Number(v) || 0 }))
      .filter((r) => r.quantity > 0)
    if (!receipts.length) return toast('Enter at least one quantity to receive.')
    setBusy(true)
    try {
      await onSave(poId, { receipts })
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" style={{ width: 'min(600px,100%)' }}>
        <h2>Receive items</h2>
        <LoadState loading={loading} error={error}>
          {po ? (
            <>
              <p>
                {po.poNumber} · <span className="inv-pill blue">{label(po.status)}</span> — enter the quantity delivered for each line.
              </p>
              <div className="table-wrap">
                <table className="inv-table">
                  <thead>
                    <tr>
                      <th>PRODUCT</th>
                      <th>ORDERED</th>
                      <th>RECEIVED</th>
                      <th>RECEIVE NOW</th>
                    </tr>
                  </thead>
                  <tbody>
                    {po.items.map((i) => {
                      const remaining = Math.max(i.quantityOrdered - i.quantityReceived, 0)
                      return (
                        <tr key={i.id}>
                          <td><code>{i.product?.sku}</code> {i.product?.name}</td>
                          <td className="inv-num">{i.quantityOrdered}</td>
                          <td>{i.quantityReceived}</td>
                          <td>
                            <input
                              type="number"
                              min="0"
                              max={remaining}
                              value={qty[i.productId] ?? ''}
                              disabled={remaining === 0}
                              onChange={(e) => setQty((prev) => ({ ...prev, [i.productId]: e.target.value }))}
                              style={{ width: 90 }}
                              aria-label={`Receive quantity for ${i.product?.name}`}
                            />
                            {remaining === 0 ? <span className="inv-pill green" style={{ marginLeft: 6 }}>full</span> : null}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              <div className="modal-actions">
                <button className="btn" onClick={onClose}>Cancel</button>
                <button className="btn primary" disabled={busy} onClick={submit}>Receive &amp; update stock</button>
              </div>
            </>
          ) : (
            <p className="inv-hint">Loading.</p>
          )}
        </LoadState>
      </section>
    </div>
  )
}
