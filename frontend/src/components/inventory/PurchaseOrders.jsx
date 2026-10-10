import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import LoadState from '../ui/LoadState'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { day, label, money, statusClass } from './invFormat'
import POFormModal from './POFormModal'
import ReceivePOModal from './ReceivePOModal'

const FILTERS = [
  ['', 'All'],
  ['draft', 'Draft'],
  ['ordered', 'Ordered'],
  ['partially_received', 'Part received'],
  ['received', 'Received'],
]

export default function PurchaseOrders() {
  const toast = useToast()
  const [status, setStatus] = useState('')
  const [creating, setCreating] = useState(false)
  const [receiving, setReceiving] = useState(null)
  const [viewId, setViewId] = useState(null)

  const { data: supData } = useApi('/api/inventory/suppliers?status=all')
  const suppliers = supData?.suppliers ?? []
  const supplierName = (id) => suppliers.find((s) => s.id === id)?.name || `Supplier #${id}`

  const { data, loading, error } = useApi('/api/inventory/purchase-orders?' + new URLSearchParams(status ? { status } : {}))
  const orders = data?.purchaseOrders ?? []

  const { data: detail } = useApi(viewId ? `/api/inventory/purchase-orders/${viewId}` : null)

  const changed = () => window.dispatchEvent(new Event('nexus:changed'))

  async function createPO(body) {
    await api('/api/inventory/purchase-orders', { method: 'POST', body: JSON.stringify(body) })
    toast('Purchase order created.')
    setCreating(false)
    changed()
  }

  async function receivePO(poId, body) {
    await api(`/api/inventory/purchase-orders/${poId}/receive`, { method: 'POST', body: JSON.stringify(body) })
    toast('Received items and updated stock.')
    setReceiving(null)
    changed()
  }

  const canReceive = (po) => po.status !== 'received' && po.status !== 'cancelled'

  return (
    <>
      <div className="inv-bar">
        <div className="inv-seg">
          {FILTERS.map(([v, l]) => (
            <button key={v || 'all'} className={status === v ? 'on' : ''} onClick={() => setStatus(v)}>{l}</button>
          ))}
        </div>
        <span className="spacer" />
        <button className="btn primary" onClick={() => setCreating(true)}>
          <Icon name="plus" /> New purchase order
        </button>
      </div>

      <LoadState loading={loading} error={error}>
        <section className="card" style={{ padding: 14 }}>
          <div className="table-wrap">
            <table className="inv-table">
              <thead>
                <tr>
                  <th>PO NUMBER</th>
                  <th>SUPPLIER</th>
                  <th>STATUS</th>
                  <th className="hide-sm">EXPECTED</th>
                  <th className="hide-sm">CREATED</th>
                  <th>TOTAL</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {orders.length === 0 ? (
                  <tr>
                    <td colSpan={7} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                      No purchase orders {status ? `with status "${label(status)}"` : ''} yet.
                    </td>
                  </tr>
                ) : null}
                {orders.map((po) => (
                  <tr className="row" key={po.id}>
                    <td><code>{po.poNumber}</code></td>
                    <td>{supplierName(po.supplierId)}</td>
                    <td><span className={`inv-pill ${statusClass(po.status)}`}>{label(po.status)}</span></td>
                    <td className="hide-sm">{day(po.expectedDate)}</td>
                    <td className="hide-sm">{day(po.created)}</td>
                    <td className="inv-num">{money(po.totalAmount)}</td>
                    <td>
                      <div className="inv-actions">
                        <button className="btn small" onClick={() => setViewId(po.id)}>View</button>
                        {canReceive(po) ? (
                          <button className="btn small" onClick={() => setReceiving(po.id)}>Receive</button>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </LoadState>

      {viewId ? (
        <POViewModal po={detail} supplierName={supplierName} onClose={() => setViewId(null)} onReceive={() => { setReceiving(viewId); setViewId(null) }} />
      ) : null}
      {creating ? <POFormModal onClose={() => setCreating(false)} onSave={createPO} /> : null}
      {receiving ? <ReceivePOModal poId={receiving} onClose={() => setReceiving(null)} onSave={receivePO} /> : null}
    </>
  )
}

function POViewModal({ po, supplierName, onClose, onReceive }) {
  const canReceive = po && po.status !== 'received' && po.status !== 'cancelled'
  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" style={{ width: 'min(620px,100%)' }}>
        <h2>{po ? po.poNumber : 'Purchase order'}</h2>
        {po ? (
          <>
            <p>
              {supplierName(po.supplierId)} · <span className={`inv-pill ${statusClass(po.status)}`}>{label(po.status)}</span>
              {po.expectedDate ? ` · expected ${day(po.expectedDate)}` : ''}
            </p>
            <div className="table-wrap">
              <table className="inv-table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>PRODUCT</th>
                    <th>ORDERED</th>
                    <th>RECEIVED</th>
                    <th>UNIT COST</th>
                    <th>LINE</th>
                  </tr>
                </thead>
                <tbody>
                  {po.items.map((i) => (
                    <tr key={i.id}>
                      <td><code>{i.product?.sku}</code></td>
                      <td>{i.product?.name}</td>
                      <td className="inv-num">{i.quantityOrdered}</td>
                      <td>{i.quantityReceived}</td>
                      <td>{money(i.unitCost)}</td>
                      <td className="inv-num">{money(i.quantityOrdered * i.unitCost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="inv-total"><span>Total</span><span>{money(po.totalAmount)}</span></div>
            {po.notes ? <p className="inv-hint" style={{ fontSize: 10.5 }}>Notes: {po.notes}</p> : null}
            <div className="modal-actions">
              <button className="btn" onClick={onClose}>Close</button>
              {canReceive ? <button className="btn primary" onClick={onReceive}>Receive items</button> : null}
            </div>
          </>
        ) : (
          <p className="inv-hint">Loading.</p>
        )}
      </section>
    </div>
  )
}
