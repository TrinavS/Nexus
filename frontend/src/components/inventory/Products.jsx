import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import LoadState from '../ui/LoadState'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { money, statusClass } from './invFormat'
import ProductFormModal from './ProductFormModal'
import AdjustStockModal from './AdjustStockModal'

const PAGE = 50

export default function Products({ lowStockOnly, onClearLowStock }) {
  const toast = useToast()
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('active')
  const [limit, setLimit] = useState(PAGE)
  const [editing, setEditing] = useState(null)
  const [adjusting, setAdjusting] = useState(null)

  const { data: catData } = useApi('/api/inventory/categories')
  const categories = catData?.categories ?? []

  const q = new URLSearchParams()
  if (search.trim()) q.set('q', search.trim())
  if (category) q.set('category', category)
  if (status && status !== 'all') q.set('status', status)
  if (lowStockOnly) q.set('lowStock', 'true')
  q.set('limit', limit)
  const { data, loading, error } = useApi('/api/inventory/products?' + q)
  const products = data?.products ?? []

  const changed = () => window.dispatchEvent(new Event('nexus:changed'))

  async function saveProduct(body) {
    if (editing.id) {
      await api(`/api/inventory/products/${editing.id}`, { method: 'PUT', body: JSON.stringify(body) })
      toast(`Updated ${body.name}.`)
    } else {
      await api('/api/inventory/products', { method: 'POST', body: JSON.stringify(body) })
      toast(`Added ${body.name}.`)
    }
    setEditing(null)
    changed()
  }

  async function adjustStock(body) {
    await api(`/api/inventory/stock/${adjusting.id}/adjust`, { method: 'POST', body: JSON.stringify(body) })
    toast(`Stock updated for ${adjusting.sku}.`)
    setAdjusting(null)
    changed()
  }

  async function discontinue(p) {
    if (!window.confirm(`Discontinue ${p.name}? It stays in history but is hidden from active lists.`)) return
    try {
      await api(`/api/inventory/products/${p.id}`, { method: 'DELETE' })
      toast(`${p.name} discontinued.`)
      changed()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <div className="inv-bar">
        <label className="inv-search">
          <Icon name="search" size={14} />
          <input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setLimit(PAGE)
            }}
            placeholder="Search SKU, name, description…"
            aria-label="Search products"
          />
        </label>
        <select className="select" value={category} aria-label="Category" onChange={(e) => { setCategory(e.target.value); setLimit(PAGE) }}>
          <option value="">All categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>
        <select className="select" value={status} aria-label="Status" onChange={(e) => { setStatus(e.target.value); setLimit(PAGE) }}>
          <option value="active">Active</option>
          <option value="discontinued">Discontinued</option>
          <option value="all">All</option>
        </select>
        {lowStockOnly ? (
          <button className="inv-pill amber" style={{ border: 0, cursor: 'pointer' }} onClick={onClearLowStock}>
            Low stock only · clear ✕
          </button>
        ) : null}
        <span className="spacer" />
        <button className="btn primary" onClick={() => setEditing({})}>
          <Icon name="plus" /> Add product
        </button>
      </div>

      <LoadState loading={loading} error={error}>
        <section className="card" style={{ padding: 14 }}>
          <div className="table-wrap">
            <table className="inv-table">
              <thead>
                <tr>
                  <th>SKU</th>
                  <th>PRODUCT</th>
                  <th className="hide-sm">CATEGORY</th>
                  <th>ON HAND</th>
                  <th className="hide-sm">RESERVED</th>
                  <th>AVAILABLE</th>
                  <th className="hide-sm">REORDER AT</th>
                  <th className="hide-sm">UNIT COST</th>
                  <th className="hide-sm">SALE</th>
                  <th>STATUS</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {products.length === 0 ? (
                  <tr>
                    <td colSpan={11} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                      {lowStockOnly
                        ? 'Nothing is below its reorder point.'
                        : search || category
                          ? 'No products match these filters.'
                          : 'No products yet. Add one to get started.'}
                    </td>
                  </tr>
                ) : null}
                {products.map((p) => (
                  <tr className="row" key={p.id}>
                    <td><code>{p.sku}</code></td>
                    <td><b style={{ color: 'var(--ink)' }}>{p.name}</b></td>
                    <td className="hide-sm">{p.category || <span className="inv-muted">—</span>}</td>
                    <td className="inv-num">{p.quantityOnHand}</td>
                    <td className="hide-sm">{p.quantityReserved > 0 ? <span className="inv-pill amber">{p.quantityReserved}</span> : <span className="inv-muted">0</span>}</td>
                    <td className={p.isLowStock ? 'inv-low' : 'inv-num'}>{p.quantityAvailable}</td>
                    <td className="hide-sm">{p.reorderPoint}</td>
                    <td className="hide-sm">{money(p.unitCost)}</td>
                    <td className="hide-sm">{money(p.salePrice)}</td>
                    <td><span className={`inv-pill ${statusClass(p.status)}`}>{p.status}</span></td>
                    <td>
                      <div className="inv-actions">
                        <button className="btn small" title="Edit" onClick={() => setEditing(p)}><Icon name="edit" size={14} /></button>
                        <button className="btn small" title="Adjust stock" onClick={() => setAdjusting(p)}><Icon name="layers" size={14} /></button>
                        <button className="btn small" title="Discontinue" onClick={() => discontinue(p)}><Icon name="trash" size={14} /></button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data && products.length < data.total ? (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 4px 0', fontSize: 10, color: '#8d94a2' }}>
              <span>Showing {products.length} of {data.total}</span>
              <button className="btn small" onClick={() => setLimit((l) => l + PAGE)}>Load more</button>
            </div>
          ) : null}
        </section>
      </LoadState>

      {editing ? (
        <ProductFormModal product={editing.id ? editing : null} categories={categories} onClose={() => setEditing(null)} onSave={saveProduct} />
      ) : null}
      {adjusting ? (
        <AdjustStockModal product={adjusting} onClose={() => setAdjusting(null)} onSave={adjustStock} />
      ) : null}
    </>
  )
}
