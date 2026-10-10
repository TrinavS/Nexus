import { useState } from 'react'
import Icon from '../icons/Icon'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import { useApi } from '../hooks/useApi'
import { money0 } from '../components/inventory/invFormat'
import LowStockBanner from '../components/inventory/LowStockBanner'
import Products from '../components/inventory/Products'
import PurchaseOrders from '../components/inventory/PurchaseOrders'
import Suppliers from '../components/inventory/Suppliers'
import StockMovements from '../components/inventory/StockMovements'
import ReorderSuggestions from '../components/inventory/ReorderSuggestions'

const TABS = [
  { id: 'overview', label: 'Overview', icon: 'grid' },
  { id: 'products', label: 'Products', icon: 'box' },
  { id: 'orders', label: 'Purchase Orders', icon: 'file' },
  { id: 'suppliers', label: 'Suppliers', icon: 'users' },
  { id: 'movements', label: 'Movements', icon: 'activity' },
]

export default function Inventory() {
  const [tab, setTab] = useState('overview')
  const [lowStockOnly, setLowStockOnly] = useState(false)
  const { data: summary } = useApi('/api/inventory/summary')
  const { data: lowStock } = useApi('/api/inventory/low-stock')
  const low = lowStock?.products ?? []
  const lowCount = summary?.lowStockCount ?? low.length

  const reviewLowStock = () => {
    setLowStockOnly(true)
    setTab('products')
  }

  return (
    <>
      <PageHeading
        eyebrow="OPERATIONS"
        title="Inventory"
        desc="Track products and stock, order from suppliers, and let agents check and reserve inventory while they work."
      />

      <div className="metrics">
        <Metric label="Products" value={summary ? summary.totalProducts.toLocaleString() : '—'} note="active in the catalogue" icon="box" />
        <Metric label="Low stock" value={summary ? String(lowCount) : '—'} note={lowCount ? 'at or below reorder point' : 'all above reorder point'} icon="alert" />
        <Metric label="Open purchase orders" value={summary ? String(summary.pendingPurchaseOrders) : '—'} note="draft, ordered or part received" icon="file" />
        <Metric label="Stock value" value={summary ? money0(summary.stockValue) : '—'} note="at unit cost" icon="dollar" />
        <Metric label="Active reservations" value={summary ? String(summary.activeReservations) : '—'} note="held for open orders" icon="lock" />
      </div>

      {lowCount > 0 ? <LowStockBanner count={lowCount} onReview={reviewLowStock} /> : null}

      <div className="inv-bar">
        <div className="inv-seg" role="tablist" aria-label="Inventory section">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? 'on' : ''} onClick={() => setTab(t.id)}>
              <Icon name={t.icon} size={13} /> {t.label}
            </button>
          ))}
        </div>
      </div>

      {tab === 'overview' ? (
        <Overview low={low} onReview={reviewLowStock} go={setTab} />
      ) : null}
      {tab === 'products' ? <Products lowStockOnly={lowStockOnly} onClearLowStock={() => setLowStockOnly(false)} /> : null}
      {tab === 'orders' ? <PurchaseOrders /> : null}
      {tab === 'suppliers' ? <Suppliers /> : null}
      {tab === 'movements' ? <StockMovements /> : null}
    </>
  )
}

function Overview({ low, onReview, go }) {
  return (
    <div className="dashboard-grid">
      <section className="card" style={{ padding: 16 }}>
        <h3 style={{ margin: '0 0 12px' }}>Jump to</h3>
        <div className="inv-summary" style={{ margin: 0 }}>
          <button className="inv-tile" style={{ cursor: 'pointer', textAlign: 'left' }} onClick={() => go('products')}>
            <span>Products</span>
            <b><Icon name="box" size={20} /></b>
          </button>
          <button className="inv-tile" style={{ cursor: 'pointer', textAlign: 'left' }} onClick={() => go('orders')}>
            <span>Purchase orders</span>
            <b><Icon name="file" size={20} /></b>
          </button>
          <button className="inv-tile" style={{ cursor: 'pointer', textAlign: 'left' }} onClick={() => go('suppliers')}>
            <span>Suppliers</span>
            <b><Icon name="users" size={20} /></b>
          </button>
          <button className="inv-tile" style={{ cursor: 'pointer', textAlign: 'left' }} onClick={() => go('movements')}>
            <span>Movements</span>
            <b><Icon name="activity" size={20} /></b>
          </button>
        </div>
      </section>

      {low.length > 0 ? (
        <section className="card" style={{ padding: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
            <h3 style={{ margin: 0 }}>Low stock ({low.length})</h3>
            <button className="link-btn" onClick={onReview}>
              Review <Icon name="arrow" size={12} />
            </button>
          </div>
          <div className="table-wrap">
            <table className="inv-table">
              <thead>
                <tr>
                  <th>SKU</th>
                  <th>Product</th>
                  <th>Available</th>
                  <th>Reorder at</th>
                </tr>
              </thead>
              <tbody>
                {low.slice(0, 6).map((p) => (
                  <tr key={p.id}>
                    <td><code>{p.sku}</code></td>
                    <td>{p.name}</td>
                    <td className="inv-low">{p.quantityAvailable}</td>
                    <td>{p.reorderPoint}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <ReorderSuggestions />
    </div>
  )
}
