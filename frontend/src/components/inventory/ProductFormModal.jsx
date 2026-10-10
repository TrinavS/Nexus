import { useEffect, useState } from 'react'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'

const BLANK = {
  sku: '', name: '', description: '', category: '', unitCost: '', salePrice: '',
  reorderPoint: 10, reorderQty: 50, supplierId: '', status: 'active',
}

export default function ProductFormModal({ product, categories, onClose, onSave }) {
  const toast = useToast()
  const editing = Boolean(product)
  const [f, setF] = useState(BLANK)
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState({})
  const { data: supData } = useApi('/api/inventory/suppliers')
  const suppliers = supData?.suppliers ?? []

  useEffect(() => {
    if (product) {
      setF({
        sku: product.sku || '',
        name: product.name || '',
        description: product.description || '',
        category: product.category || '',
        unitCost: product.unitCost ?? '',
        salePrice: product.salePrice ?? '',
        reorderPoint: product.reorderPoint ?? 10,
        reorderQty: product.reorderQty ?? 50,
        supplierId: product.supplierId ?? '',
        status: product.status || 'active',
      })
    }
  }, [product])

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  const set = (k) => (e) => setF((prev) => ({ ...prev, [k]: e.target.value }))

  function validate() {
    const next = {}
    if (!f.sku.trim()) next.sku = 'SKU is required'
    if (!f.name.trim()) next.name = 'Name is required'
    if (f.unitCost !== '' && Number(f.unitCost) < 0) next.unitCost = 'Must be zero or more'
    if (f.salePrice !== '' && Number(f.salePrice) < 0) next.salePrice = 'Must be zero or more'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  async function submit() {
    if (!validate()) return
    setBusy(true)
    try {
      const body = {
        sku: f.sku.trim().toUpperCase(),
        name: f.name.trim(),
        description: f.description.trim(),
        category: f.category.trim(),
        unitCost: Number(f.unitCost) || 0,
        salePrice: Number(f.salePrice) || 0,
        reorderPoint: Number(f.reorderPoint) || 0,
        reorderQty: Number(f.reorderQty) || 0,
        supplierId: f.supplierId ? Number(f.supplierId) : null,
        status: f.status,
      }
      if (editing) delete body.sku
      await onSave(body)
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="inv-prod-title" style={{ width: 'min(560px,100%)' }}>
        <h2 id="inv-prod-title">{editing ? `Edit ${product.sku}` : 'Add a product'}</h2>
        <p>{editing ? 'Update pricing, reorder rules and the preferred supplier.' : 'New products start with zero stock. Receive a purchase order or adjust stock to add units.'}</p>
        <div className="inv-grid" style={{ marginTop: 14 }}>
          <div className="inv-field">
            <label htmlFor="p-sku">SKU *</label>
            <input id="p-sku" value={f.sku} maxLength={40} onChange={set('sku')} disabled={editing} autoFocus={!editing} placeholder="BOX-001" />
            {errors.sku ? <span className="err">{errors.sku}</span> : null}
          </div>
          <div className="inv-field">
            <label htmlFor="p-name">Name *</label>
            <input id="p-name" value={f.name} maxLength={120} onChange={set('name')} />
            {errors.name ? <span className="err">{errors.name}</span> : null}
          </div>
          <div className="inv-field">
            <label htmlFor="p-cat">Category</label>
            <input id="p-cat" value={f.category} maxLength={60} onChange={set('category')} list="inv-cats" placeholder="Packaging" />
            <datalist id="inv-cats">
              {categories.map((c) => <option key={c} value={c} />)}
            </datalist>
          </div>
          <div className="inv-field">
            <label htmlFor="p-status">Status</label>
            <select id="p-status" value={f.status} onChange={set('status')}>
              <option value="active">Active</option>
              <option value="discontinued">Discontinued</option>
            </select>
          </div>
          <div className="inv-field wide">
            <label htmlFor="p-desc">Description</label>
            <textarea id="p-desc" rows={2} value={f.description} maxLength={300} onChange={set('description')} />
          </div>
          <div className="inv-field">
            <label htmlFor="p-cost">Unit cost ($)</label>
            <input id="p-cost" type="number" min="0" step="0.01" value={f.unitCost} onChange={set('unitCost')} />
            {errors.unitCost ? <span className="err">{errors.unitCost}</span> : null}
          </div>
          <div className="inv-field">
            <label htmlFor="p-price">Sale price ($)</label>
            <input id="p-price" type="number" min="0" step="0.01" value={f.salePrice} onChange={set('salePrice')} />
            {errors.salePrice ? <span className="err">{errors.salePrice}</span> : null}
          </div>
          <div className="inv-field">
            <label htmlFor="p-point">Reorder point</label>
            <input id="p-point" type="number" min="0" value={f.reorderPoint} onChange={set('reorderPoint')} />
            <span className="inv-hint">Alert when available stock reaches this.</span>
          </div>
          <div className="inv-field">
            <label htmlFor="p-qty">Reorder quantity</label>
            <input id="p-qty" type="number" min="0" value={f.reorderQty} onChange={set('reorderQty')} />
            <span className="inv-hint">Suggested amount to re-order.</span>
          </div>
          <div className="inv-field wide">
            <label htmlFor="p-sup">Preferred supplier</label>
            <select id="p-sup" value={f.supplierId} onChange={set('supplierId')}>
              <option value="">— None —</option>
              {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy} onClick={submit}>
            {editing ? 'Save changes' : 'Add product'}
          </button>
        </div>
      </section>
    </div>
  )
}
