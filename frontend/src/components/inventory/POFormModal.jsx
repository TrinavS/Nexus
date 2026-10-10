import { useEffect, useMemo, useState } from 'react'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { money } from './invFormat'

const blankLine = { productId: '', quantity: '', unitCost: '' }

export default function POFormModal({ onClose, onSave }) {
  const toast = useToast()
  const [supplierId, setSupplierId] = useState('')
  const [notes, setNotes] = useState('')
  const [lines, setLines] = useState([{ ...blankLine }])
  const [busy, setBusy] = useState(false)

  const { data: supData } = useApi('/api/inventory/suppliers')
  const { data: prodData } = useApi('/api/inventory/products?status=active&limit=500')
  const suppliers = supData?.suppliers ?? []
  const products = prodData?.products ?? []

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  const setLine = (idx, key, value) =>
    setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, [key]: value } : l)))

  function pickProduct(idx, value) {
    const p = products.find((x) => String(x.id) === value)
    setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, productId: value, unitCost: p ? String(p.unitCost) : l.unitCost } : l)))
  }

  const total = useMemo(
    () => lines.reduce((sum, l) => sum + (Number(l.quantity) || 0) * (Number(l.unitCost) || 0), 0),
    [lines]
  )

  const valid = lines.some((l) => l.productId && Number(l.quantity) > 0 && l.unitCost !== '')

  async function submit() {
    if (!supplierId) return toast('Choose a supplier.')
    const items = lines
      .filter((l) => l.productId && Number(l.quantity) > 0)
      .map((l) => ({ productId: Number(l.productId), quantity: Number(l.quantity), unitCost: Number(l.unitCost) || 0 }))
    if (!items.length) return toast('Add at least one line item.')
    setBusy(true)
    try {
      await onSave({ supplierId: Number(supplierId), items, notes: notes.trim() })
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" style={{ width: 'min(680px,100%)' }}>
        <h2>New purchase order</h2>
        <p>Orders are created as drafts. Stock only changes when you receive the delivery.</p>

        <div className="inv-grid" style={{ marginTop: 14 }}>
          <div className="inv-field">
            <label htmlFor="po-sup">Supplier *</label>
            <select id="po-sup" value={supplierId} onChange={(e) => setSupplierId(e.target.value)} autoFocus>
              <option value="">— Select supplier —</option>
              {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
          <div className="inv-field">
            <label htmlFor="po-notes">Notes</label>
            <input id="po-notes" value={notes} maxLength={200} onChange={(e) => setNotes(e.target.value)} placeholder="Optional" />
          </div>
        </div>

        <div className="inv-lines">
          <div className="inv-line inv-line-head">
            <span>Product</span>
            <span>Qty</span>
            <span>Unit cost</span>
            <span />
          </div>
          {lines.map((l, idx) => (
            <div className="inv-line" key={idx}>
              <select value={l.productId} onChange={(e) => pickProduct(idx, e.target.value)} aria-label="Product">
                <option value="">— Select product —</option>
                {products.map((p) => <option key={p.id} value={p.id}>{p.sku} · {p.name}</option>)}
              </select>
              <input type="number" min="1" value={l.quantity} onChange={(e) => setLine(idx, 'quantity', e.target.value)} placeholder="0" aria-label="Quantity" />
              <input type="number" min="0" step="0.01" value={l.unitCost} onChange={(e) => setLine(idx, 'unitCost', e.target.value)} placeholder="0.00" aria-label="Unit cost" />
              <button className="btn small" title="Remove line" disabled={lines.length === 1} onClick={() => setLines((prev) => prev.filter((_, i) => i !== idx))}>
                <Icon name="trash" size={14} />
              </button>
            </div>
          ))}
          <button className="btn small" onClick={() => setLines((prev) => [...prev, { ...blankLine }])}>
            <Icon name="plus" size={13} /> Add line
          </button>
        </div>

        <div className="inv-total"><span>Order total</span><span>{money(total)}</span></div>

        <div className="modal-actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy || !valid} onClick={submit}>Create purchase order</button>
        </div>
      </section>
    </div>
  )
}
