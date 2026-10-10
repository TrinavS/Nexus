import { useState } from 'react'
import Icon from '../../icons/Icon'
import LoadState from '../ui/LoadState'
import { useApi } from '../../hooks/useApi'
import { day, label } from './invFormat'

const PAGE = 100

export default function StockMovements() {
  const [productId, setProductId] = useState('')
  const [type, setType] = useState('')
  const [limit, setLimit] = useState(PAGE)

  const { data: prodData } = useApi('/api/inventory/products?status=all&limit=500')
  const products = prodData?.products ?? []

  const params = new URLSearchParams()
  if (productId) params.set('productId', productId)
  params.set('limit', limit)
  const { data, loading, error } = useApi('/api/inventory/movements?' + params)
  const movements = (data?.movements ?? []).filter((m) => !type || m.type === type)

  const base = import.meta.env.VITE_API_URL || ''
  const exportHref = `${base}/api/inventory/movements/export${productId ? `?productId=${productId}` : ''}`

  return (
    <>
      <div className="inv-bar">
        <select className="select" value={productId} onChange={(e) => { setProductId(e.target.value); setLimit(PAGE) }} aria-label="Filter by product">
          <option value="">All products</option>
          {products.map((p) => <option key={p.id} value={p.id}>{p.sku} · {p.name}</option>)}
        </select>
        <div className="inv-seg">
          <button className={type === '' ? 'on' : ''} onClick={() => setType('')}>All</button>
          <button className={type === 'in' ? 'on' : ''} onClick={() => setType('in')}>Stock in</button>
          <button className={type === 'out' ? 'on' : ''} onClick={() => setType('out')}>Stock out</button>
        </div>
        <span className="spacer" />
        <a className="btn small" href={exportHref}>
          <Icon name="download" size={13} /> Export CSV
        </a>
      </div>

      <LoadState loading={loading} error={error}>
        <section className="card" style={{ padding: 14 }}>
          <div className="table-wrap">
            <table className="inv-table">
              <thead>
                <tr>
                  <th>DATE</th>
                  <th>PRODUCT</th>
                  <th>SKU</th>
                  <th>TYPE</th>
                  <th>CHANGE</th>
                  <th className="hide-sm">REASON</th>
                  <th className="hide-sm">REFERENCE</th>
                  <th className="hide-sm">BY</th>
                </tr>
              </thead>
              <tbody>
                {movements.length === 0 ? (
                  <tr>
                    <td colSpan={8} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>No stock movements recorded.</td>
                  </tr>
                ) : null}
                {movements.map((m) => (
                  <tr className="row" key={m.id}>
                    <td>{day(m.created)}</td>
                    <td>{m.product?.name || <span className="inv-muted">—</span>}</td>
                    <td><code>{m.product?.sku}</code></td>
                    <td><span className={`inv-pill ${m.type === 'in' ? 'green' : 'red'}`}>{m.type === 'in' ? 'In' : 'Out'}</span></td>
                    <td className={m.type === 'in' ? 'inv-num' : 'inv-low'}>
                      {m.type === 'in' ? '+' : '−'}{m.quantity}
                    </td>
                    <td className="hide-sm">{label(m.reason)}</td>
                    <td className="hide-sm">{m.referenceId ? `${m.referenceType}:${m.referenceId}` : <span className="inv-muted">—</span>}</td>
                    <td className="hide-sm">{m.createdBy}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data && movements.length < data.total ? (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 4px 0', fontSize: 10, color: '#8d94a2' }}>
              <span>Showing {movements.length} of {data.total}</span>
              <button className="btn small" onClick={() => setLimit((l) => l + PAGE)}>Load more</button>
            </div>
          ) : null}
        </section>
      </LoadState>
    </>
  )
}
