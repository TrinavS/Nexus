import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { hasPending, pending, rebase } from '../components/orders/orderSync'
import Icon from '../icons/Icon'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const STORAGE_KEY = 'nexus-order-operations-v1'
const team = ['Jamie Lee', 'Ravi Shah', 'Mia Chen', 'Alex Morgan']
const stages = ['New', 'Processing', 'Ready to ship', 'Shipped', 'Delivered']

const seed = {
  orders: [
    { id: 'NS-2048', customer: 'Mira Patel', email: 'mira.patel@example.com', date: '2026-10-10', status: 'Processing', payment: 'Paid', billingSynced: true, assignee: 'Jamie Lee', source: 'Online store', items: [{ sku: 'ST-01', name: 'Everyday Tote', qty: 2, price: 48 }, { sku: 'AC-12', name: 'Canvas Pouch', qty: 1, price: 22 }], shipment: null },
    { id: 'NS-2047', customer: 'Daniel Kim', email: 'daniel.kim@example.com', date: '2026-10-10', status: 'Ready to ship', payment: 'Paid', billingSynced: true, assignee: 'Ravi Shah', source: 'Online store', items: [{ sku: 'BT-04', name: 'Studio Bottle', qty: 1, price: 36 }, { sku: 'AC-12', name: 'Canvas Pouch', qty: 2, price: 22 }], shipment: null },
    { id: 'NS-2046', customer: 'Lena Ortiz', email: 'lena.ortiz@example.com', date: '2026-10-09', status: 'Shipped', payment: 'Paid', billingSynced: true, assignee: 'Jamie Lee', source: 'Wholesale', items: [{ sku: 'ST-01', name: 'Everyday Tote', qty: 1, price: 48 }], shipment: { carrier: 'UPS', tracking: '1Z84N2W40381922418', updated: '2026-10-10', stage: 'In transit' } },
    { id: 'NS-2045', customer: 'Owen Brooks', email: 'owen.brooks@example.com', date: '2026-10-09', status: 'New', payment: 'Pending', billingSynced: false, assignee: '', source: 'Online store', items: [{ sku: 'BT-04', name: 'Studio Bottle', qty: 2, price: 36 }], shipment: null },
    { id: 'NS-2044', customer: 'Aisha Rahman', email: 'aisha.rahman@example.com', date: '2026-10-08', status: 'Delivered', payment: 'Paid', billingSynced: true, assignee: 'Ravi Shah', source: 'Online store', items: [{ sku: 'AC-12', name: 'Canvas Pouch', qty: 3, price: 22 }], shipment: { carrier: 'FedEx', tracking: '781946023159', updated: '2026-10-09', stage: 'Delivered' } },
    { id: 'NS-2043', customer: 'Noah Williams', email: 'noah.williams@example.com', date: '2026-10-08', status: 'Processing', payment: 'Refunded', billingSynced: true, assignee: 'Jamie Lee', source: 'Retail', items: [{ sku: 'ST-01', name: 'Everyday Tote', qty: 1, price: 48 }, { sku: 'BT-04', name: 'Studio Bottle', qty: 1, price: 36 }], shipment: null },
  ],
  products: [
    { sku: 'ST-01', name: 'Everyday Tote', category: 'Bags', price: 48, stock: 84 },
    { sku: 'BT-04', name: 'Studio Bottle', category: 'Drinkware', price: 36, stock: 12 },
    { sku: 'AC-12', name: 'Canvas Pouch', category: 'Accessories', price: 22, stock: 7 },
    { sku: 'WT-09', name: 'Weekend Cap', category: 'Apparel', price: 32, stock: 45 },
  ],
  notifications: [
    { order: 'NS-2046', customer: 'Lena Ortiz', type: 'Shipment update', channel: 'Email', time: 'Today, 9:42 AM', status: 'Delivered' },
    { order: 'NS-2047', customer: 'Daniel Kim', type: 'Order confirmation', channel: 'Email', time: 'Today, 8:58 AM', status: 'Delivered' },
    { order: 'NS-2044', customer: 'Aisha Rahman', type: 'Delivery confirmation', channel: 'Email', time: 'Yesterday, 4:16 PM', status: 'Delivered' },
  ],
  lastSync: 'Today, 9:40 AM',
}

const SEED_IDS = new Set(seed.orders.map((order) => order.id))   // the example orders; the server keeps them flagged so reports can leave them out

function loadState() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY))
    if (saved && Array.isArray(saved.orders) && Array.isArray(saved.products)) return { ...seed, ...saved }
  } catch {
    // Use the sample data when browser storage is unavailable.
  }
  return seed
}

const money = (value) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' }).format(Number(value) || 0)
const orderTotal = (order) => order.items.reduce((sum, item) => sum + Number(item.price) * Number(item.qty), 0)
const orderUnits = (order) => order.items.reduce((sum, item) => sum + Number(item.qty), 0)
const dateLabel = (date) => new Date(date + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
const today = () => new Date().toISOString().slice(0, 10)

function Status({ value, payment = false }) {
  return <span className={'order-status ' + (payment ? 'payment-' : 'status-') + value.toLowerCase().replaceAll(' ', '-')}>{value}</span>
}

function Overlay({ title, subtitle, onClose, children, wide = false }) {
  return (
    <div className="orders-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className={'orders-modal' + (wide ? ' wide' : '')} role="dialog" aria-modal="true" aria-label={title}>
        <header className="orders-modal-head">
          <div><h2>{title}</h2><p>{subtitle}</p></div>
          <button className="orders-close" onClick={onClose} aria-label="Close"><Icon name="close" /></button>
        </header>
        {children}
      </section>
    </div>
  )
}

export default function Orders() {
  const toast = useToast()
  const { data: campaignsData } = useApi('/api/marketing/campaigns')
  const campaigns = campaignsData?.campaigns ?? []
  const [data, setData] = useState(loadState)
  const [view, setView] = useState('Orders')
  const [query, setQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [paymentFilter, setPaymentFilter] = useState('')
  const [params] = useSearchParams()
  const [selectedId, setSelectedId] = useState(params.get('order'))   // /orders?order=NS-2049 opens that order (linked from the CRM)
  const [modal, setModal] = useState('')
  const [editProduct, setEditProduct] = useState(null)
  const [packingOrder, setPackingOrder] = useState(null)

  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(data)) } catch { /* in-memory demo remains usable */ }
  }, [data])

  // The server holds the real copy. We send only what changed since the last save, and the server merges it with what others saved.
  const [base, setBase] = useState(null)         // what the server last told us
  const [syncError, setSyncError] = useState('')
  const [saving, setSaving] = useState(false)
  const version = useRef(0)
  const startData = useRef(data)
  const todo = useMemo(() => (base ? pending(base, data) : null), [base, data])
  const unsaved = !!todo && hasPending(todo)

  const adopt = useCallback((server) => {
    const next = { orders: server.orders, products: server.products, notifications: server.notifications, lastSync: server.lastSync || startData.current.lastSync }
    version.current = server.version
    setBase(next)
    setSyncError('')
    setData(next)
  }, [])

  useEffect(() => {   // first load: use the server's orders, or upload what this browser already has
    let cancelled = false
    api('/api/orders/state').then(async (server) => {
      if (cancelled) return
      if (!server.empty) return adopt(server)
      const mine = { ...startData.current, orders: startData.current.orders.map((order) => (SEED_IDS.has(order.id) ? { ...order, sample: true } : order)) }
      const empty = { orders: [], products: server.products, notifications: [], lastSync: '' }
      try {
        const out = await api('/api/orders/sync', { method: 'POST', body: JSON.stringify(pending(empty, mine)) })
        if (!cancelled) adopt(out.state)
      } catch (e) {
        if (!cancelled) setSyncError(e.message)
      }
    }).catch((e) => !cancelled && setSyncError(e.message))
    return () => { cancelled = true }
  }, [adopt])

  useEffect(() => {   // save a moment after the last change
    if (!unsaved || syncError || saving) return undefined
    const timer = setTimeout(async () => {
      setSaving(true)
      try {
        const out = await api('/api/orders/sync', { method: 'POST', body: JSON.stringify(todo) })
        version.current = out.state.version
        setBase(out.state)
        setData((current) => rebase(base, current, out.state, out.renamed))
        const renamedTo = Object.values(out.renamed || {})
        if (renamedTo.length) toast('Someone else used that order number, so it was saved as ' + renamedTo.join(', ') + '.')
        if (out.conflicts.length) toast(out.conflicts[0].note + (out.conflicts.length > 1 ? ` (and ${out.conflicts.length - 1} more)` : ''))
      } catch (e) {
        setSyncError(e.message)
      } finally {
        setSaving(false)
      }
    }, 500)
    return () => clearTimeout(timer)
  }, [unsaved, syncError, saving, todo, base, toast])

  useEffect(() => {   // coming back to the tab: pick up changes other people saved
    const refresh = () => document.visibilityState === 'visible' && base && !unsaved && !saving &&
      api('/api/orders/state').then((server) => server.version !== version.current && !server.empty && adopt(server)).catch(() => {})
    document.addEventListener('visibilitychange', refresh)
    window.addEventListener('focus', refresh)
    return () => { document.removeEventListener('visibilitychange', refresh); window.removeEventListener('focus', refresh) }
  }, [base, unsaved, saving, adopt])

  async function removeSamples() {
    if (!window.confirm('Remove the sample orders? Orders you added yourself are kept.')) return
    try {
      const r = await api('/api/orders/sample', { method: 'DELETE' })
      adopt(r)
      toast(r.removed + ' sample order' + (r.removed === 1 ? '' : 's') + ' removed.')
    } catch (e) {
      toast(e.message)
    }
  }
  const sampleCount = data.orders.filter((order) => order.sample).length

  const selected = data.orders.find((order) => order.id === selectedId) || null
  const activeOrders = data.orders.filter((order) => !['Delivered', 'Cancelled'].includes(order.status))
  const fulfilmentOrders = data.orders.filter((order) => ['New', 'Processing', 'Ready to ship'].includes(order.status))
  const filtered = useMemo(() => data.orders.filter((order) => {
    const searchable = [order.id, order.customer, order.email, order.status, order.payment, order.assignee, ...order.items.map((item) => item.name)].join(' ').toLowerCase()
    return searchable.includes(query.trim().toLowerCase()) && (!statusFilter || order.status === statusFilter) && (!paymentFilter || order.payment === paymentFilter)
  }).sort((a, b) => b.date.localeCompare(a.date) || b.id.localeCompare(a.id)), [data.orders, query, statusFilter, paymentFilter])

  function updateOrder(id, updates) {
    setData((current) => ({ ...current, orders: current.orders.map((order) => order.id === id ? { ...order, ...updates } : order) }))
  }

  function createOrder(values) {
    const id = 'NS-' + (Math.max(2048, ...data.orders.map((order) => Number(String(order.id).replace(/\D/g, '')) || 0)) + 1)
    const items = values.items.map((line) => {
      const product = data.products.find((item) => item.sku === line.sku)
      return { sku: product.sku, name: product.name, qty: Number(line.qty), price: Number(product.price) }
    })
    const campaign = campaigns.find((item) => String(item.id) === values.campaignId)
    setData((current) => ({ ...current, orders: [{ id, customer: values.customer, email: values.email, date: today(), status: 'New', payment: values.payment, billingSynced: false, assignee: '', source: values.source, campaignId: campaign?.id || null, campaignName: campaign?.name || '', items, shipment: null }, ...current.orders] }))
    setModal('')
    setView('Orders')
    toast('Order ' + id + ' created.')
  }

  function saveProduct(values) {
    const product = { sku: values.sku.toUpperCase(), name: values.name, category: values.category, price: Number(values.price), stock: Number(values.stock) }
    setData((current) => {
      const exists = current.products.some((item) => item.sku === product.sku)
      return { ...current, products: exists ? current.products.map((item) => item.sku === product.sku ? product : item) : [...current.products, product] }
    })
    setModal('')
    setEditProduct(null)
    toast('Product saved.')
  }

  function sendUpdate(order, type = 'Order update', channel = 'Email') {
    setData((current) => ({
      ...current,
      notifications: [{ order: order.id, customer: order.customer, type, channel, time: 'Today, ' + new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }), status: 'Delivered' }, ...current.notifications],
    }))
    setModal('')
    toast('Customer update sent to ' + order.customer + '.')
  }

  function syncPayment(order) {
    if (order) updateOrder(order.id, { billingSynced: true })
    else setData((current) => ({ ...current, orders: current.orders.map((item) => ({ ...item, billingSynced: true })) }))
    setData((current) => ({ ...current, lastSync: 'Today, ' + new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) }))
    toast('Billing sync preview complete.')
  }

  function createShipment(values) {
    const order = data.orders.find((item) => item.id === values.orderId)
    if (!order) return
    const shipment = { carrier: values.carrier, tracking: values.tracking || 'NS' + Date.now().toString().slice(-10), updated: today(), stage: 'Label created' }
    updateOrder(order.id, { shipment, status: 'Shipped' })
    setData((current) => ({ ...current, notifications: [{ order: order.id, customer: order.customer, type: 'Shipment update', channel: 'Email', time: 'Today, ' + new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }), status: 'Delivered' }, ...current.notifications] }))
    setModal('')
    setSelectedId(null)
    setView('Shipments')
    toast('Shipment created for ' + order.id + '.')
  }

  function advanceOrder(order) {
    const index = stages.indexOf(order.status)
    if (index < stages.length - 1) {
      const status = stages[index + 1]
      updateOrder(order.id, { status, ...(status === 'Delivered' && order.shipment ? { shipment: { ...order.shipment, stage: 'Delivered', updated: today() } } : {}) })
      toast(order.id + ' moved to ' + status + '.')
    }
  }

  function exportOrders() {
    const rows = [['Order', 'Customer', 'Email', 'Date', 'Status', 'Payment', 'Owner', 'Items', 'Total'], ...data.orders.map((order) => [order.id, order.customer, order.email, order.date, order.status, order.payment, order.assignee, order.items.map((item) => item.name + ' x' + item.qty).join('; '), orderTotal(order).toFixed(2)])]
    const csv = rows.map((row) => row.map((value) => '"' + String(value).replaceAll('"', '""') + '"').join(',')).join('\n')
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'nexus-orders.csv'
    link.click()
    URL.revokeObjectURL(url)
  }

  const paidValue = data.orders.filter((order) => order.payment === 'Paid').reduce((sum, order) => sum + orderTotal(order), 0)
  const pageTitle = { Orders: 'Orders', Products: 'Products', Fulfilment: 'Fulfilment', Shipments: 'Shipments', Notifications: 'Customer notifications', Billing: 'Billing sync' }[view]

  return (
    <div className="orders-page">
      <PageHeading eyebrow="MANAGE" title={pageTitle} desc="Manage purchases from order creation to delivery.">
        <span className={'orders-sync' + (syncError ? ' bad' : '')} role="status">
          {syncError ? <>Not saved to the server. <button className="link-btn" onClick={() => setSyncError('')}>Try again</button></> : base === null ? 'Connecting…' : unsaved || saving ? 'Saving…' : 'Saved to the server'}
        </span>
        {view === 'Orders' ? <button className="btn" onClick={exportOrders}><Icon name="file" /> Export</button> : null}
        {view === 'Orders' ? <button className="btn primary" onClick={() => setModal('new-order')}><Icon name="plus" /> New order</button> : null}
        {view === 'Products' ? <button className="btn primary" onClick={() => { setEditProduct(null); setModal('product') }}><Icon name="plus" /> Add product</button> : null}
        {view === 'Shipments' ? <button className="btn primary" onClick={() => setModal('shipment')}><Icon name="plus" /> Create shipment</button> : null}
        {view === 'Notifications' ? <button className="btn primary" onClick={() => setModal('notify')}><Icon name="send" /> Send update</button> : null}
        {view === 'Billing' ? <button className="btn primary" onClick={() => syncPayment()}><Icon name="refresh" /> Sync payments</button> : null}
      </PageHeading>

      {sampleCount ? (
        <div className="crm-sample">
          <span>{sampleCount} of these orders are samples so you can try the page. Add your own, then remove the samples when you’re ready. Reports leave samples out.</span>
          <button className="btn small" onClick={removeSamples}><Icon name="trash" /> Remove sample orders</button>
        </div>
      ) : null}

      {view === 'Orders' ? (
        <>
          <div className="orders-metrics">
            <Metric label="Open orders" value={activeOrders.length} note="Awaiting delivery" icon="file" />
            <Metric label="Awaiting fulfilment" value={data.orders.filter((order) => ['New', 'Processing', 'Ready to ship'].includes(order.status)).length} note="New, processing or ready" icon="tasks" />
            <Metric label="In transit" value={data.orders.filter((order) => order.status === 'Shipped').length} note="Active shipments" icon="arrow" />
            <Metric label="Paid order value" value={money(paidValue)} note={'Billing sync ' + data.lastSync} icon="rupee" />
          </div>
          <div className="orders-tabs" role="tablist" aria-label="Order management sections">
            {['Orders', 'Products', 'Fulfilment', 'Shipments', 'Notifications', 'Billing'].map((tab) => <button key={tab} className={view === tab ? 'active' : ''} role="tab" aria-selected={view === tab} onClick={() => setView(tab)}>{tab}</button>)}
          </div>
          <div className="orders-toolbar">
            <label className="orders-search"><Icon name="search" size={14} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search orders, customers…" /></label>
            <select className="select" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} aria-label="Filter by order status"><option value="">All statuses</option>{stages.map((status) => <option key={status}>{status}</option>)}</select>
            <select className="select" value={paymentFilter} onChange={(event) => setPaymentFilter(event.target.value)} aria-label="Filter by payment status"><option value="">All payments</option>{['Paid', 'Pending', 'Refunded'].map((payment) => <option key={payment}>{payment}</option>)}</select>
          </div>
          <section className="card orders-table-card"><div className="table-wrap"><table className="orders-table"><thead><tr><th>ORDER / CUSTOMER</th><th>DATE</th><th>ITEMS</th><th>ORDER STATUS</th><th>PAYMENT</th><th>FULFILMENT OWNER</th><th className="align-right">TOTAL</th></tr></thead><tbody>
            {filtered.length ? filtered.map((order) => <tr key={order.id} className="orders-row" onClick={() => setSelectedId(order.id)}><td><b>{order.id}</b><small>{order.customer}</small></td><td>{dateLabel(order.date)}</td><td>{orderUnits(order)} units</td><td><Status value={order.status} /></td><td><Status value={order.payment} payment /></td><td>{order.assignee || <span className="orders-muted">Unassigned</span>}</td><td className="align-right">{money(orderTotal(order))}</td></tr>) : <tr><td colSpan="7" className="orders-empty">No orders match these filters.</td></tr>}
          </tbody></table></div></section>
        </>
      ) : null}

      {view !== 'Orders' ? <div className="orders-tabs" role="tablist" aria-label="Order management sections">{['Orders', 'Products', 'Fulfilment', 'Shipments', 'Notifications', 'Billing'].map((tab) => <button key={tab} className={view === tab ? 'active' : ''} role="tab" aria-selected={view === tab} onClick={() => setView(tab)}>{tab}</button>)}</div> : null}

      {view === 'Products' ? <Products data={data} onEdit={(product) => { setEditProduct(product); setModal('product') }} onAdd={() => { setEditProduct(null); setModal('product') }} /> : null}
      {view === 'Fulfilment' ? <Fulfilment orders={fulfilmentOrders} onAssign={(id, assignee) => updateOrder(id, { assignee })} onOpen={setSelectedId} onPacking={setPackingOrder} /> : null}
      {view === 'Shipments' ? <Shipments orders={data.orders} onOpen={setSelectedId} /> : null}
      {view === 'Notifications' ? <Notifications items={data.notifications} /> : null}
      {view === 'Billing' ? <Billing orders={data.orders} lastSync={data.lastSync} onOpen={setSelectedId} onSync={syncPayment} /> : null}

      {selected ? <OrderDrawer
        order={selected}
        products={data.products}
        onClose={() => setSelectedId(null)}
        onAssign={(assignee) => updateOrder(selected.id, { assignee })}
        onUpdate={(updates) => updateOrder(selected.id, updates)}
        onAdvance={() => advanceOrder(selected)}
        onShipment={() => setModal('shipment')}
        onNotify={() => setModal('notify')}
        onPacking={() => setPackingOrder(selected)}
        onSync={() => syncPayment(selected)}
        onToast={toast}
      /> : null}

      {modal === 'new-order' ? <NewOrderModal products={data.products} campaigns={campaigns} onClose={() => setModal('')} onCreate={createOrder} /> : null}
      {modal === 'product' ? <ProductModal product={editProduct} onClose={() => setModal('')} onSave={saveProduct} /> : null}
      {modal === 'shipment' ? <ShipmentModal orders={data.orders.filter((order) => !order.shipment && !['Delivered', 'Cancelled'].includes(order.status))} selectedId={selectedId} onClose={() => setModal('')} onCreate={createShipment} /> : null}
      {modal === 'notify' ? <NotifyModal orders={selected ? [selected] : data.orders} onClose={() => setModal('')} onSend={sendUpdate} /> : null}
      {packingOrder ? <PackingModal order={packingOrder} onClose={() => setPackingOrder(null)} /> : null}
    </div>
  )
}

function Products({ data, onEdit }) {
  return <section className="card orders-table-card"><div className="orders-section-head"><div><b>Product catalogue</b><small>{data.products.length} products · low stock flagged below 15 units</small></div></div><div className="table-wrap"><table className="orders-table"><thead><tr><th>PRODUCT</th><th>CATEGORY</th><th>PRICE</th><th>AVAILABLE STOCK</th><th>IN OPEN ORDERS</th><th /></tr></thead><tbody>{data.products.map((product) => <tr key={product.sku}><td><b>{product.name}</b><small>{product.sku}</small></td><td>{product.category}</td><td>{money(product.price)}</td><td className={product.stock < 15 ? 'stock-low' : ''}>{product.stock} units</td><td>{data.orders.filter((order) => !['Delivered', 'Cancelled'].includes(order.status)).reduce((sum, order) => sum + order.items.filter((item) => item.sku === product.sku).reduce((count, item) => count + Number(item.qty), 0), 0)}</td><td className="align-right"><button className="btn small" onClick={() => onEdit(product)}>Edit</button></td></tr>)}</tbody></table></div></section>
}

function Fulfilment({ orders, onAssign, onOpen, onPacking }) {
  return <><div className="orders-summary-line">{orders.length} open orders <span>·</span> {orders.filter((order) => !order.assignee).length} unassigned <span className="orders-muted">Assign an owner, pack the order, then dispatch.</span></div><div className="fulfil-grid">{orders.length ? orders.map((order) => <article className="card fulfil-card" key={order.id}><div className="fulfil-card-head"><div><b>{order.id} · {order.customer}</b><small>{orderUnits(order)} units · {dateLabel(order.date)}</small></div><Status value={order.status} /></div><div className="fulfil-items">{order.items.map((item) => <div key={item.sku}>{item.name}<span>× {item.qty}</span></div>)}</div><div className="fulfil-card-foot"><select className="select" value={order.assignee} onChange={(event) => onAssign(order.id, event.target.value)} aria-label={'Assign ' + order.id}><option value="">Assign owner</option>{team.map((member) => <option key={member}>{member}</option>)}</select><button className="btn small" onClick={() => onPacking(order)}>Packing list</button><button className="btn small" onClick={() => onOpen(order.id)}>Details</button></div></article>) : <div className="card orders-empty">No orders waiting for fulfilment.</div>}</div></>
}

function Shipments({ orders, onOpen }) {
  const shipments = orders.filter((order) => order.shipment).sort((a, b) => (b.shipment.updated || '').localeCompare(a.shipment.updated || ''))
  return <section className="card orders-table-card"><div className="orders-section-head"><div><b>Shipment tracking</b><small>{shipments.length} active shipment records</small></div></div><div className="table-wrap"><table className="orders-table"><thead><tr><th>ORDER / CUSTOMER</th><th>CARRIER</th><th>TRACKING NUMBER</th><th>SHIPMENT STATUS</th><th>LAST UPDATE</th><th /></tr></thead><tbody>{shipments.length ? shipments.map((order) => <tr key={order.id}><td><b>{order.id}</b><small>{order.customer}</small></td><td>{order.shipment.carrier}</td><td className="tracking-number">{order.shipment.tracking}</td><td><Status value={order.shipment.stage || order.status} /></td><td>{dateLabel(order.shipment.updated || order.date)}</td><td className="align-right"><button className="btn small" onClick={() => onOpen(order.id)}>Details</button></td></tr>) : <tr><td colSpan="6" className="orders-empty">No shipments created yet.</td></tr>}</tbody></table></div></section>
}

function Notifications({ items }) {
  return <section className="card orders-table-card"><div className="orders-section-head"><div><b>Customer update history</b><small>{items.length} notifications · email and SMS workflow preview</small></div></div><div className="table-wrap"><table className="orders-table"><thead><tr><th>CUSTOMER</th><th>ORDER</th><th>UPDATE</th><th>CHANNEL</th><th>SENT</th><th>DELIVERY</th></tr></thead><tbody>{items.length ? items.map((item, index) => <tr key={item.order + item.time + index}><td><b>{item.customer}</b></td><td>{item.order}</td><td>{item.type}</td><td>{item.channel}</td><td>{item.time}</td><td><Status value={item.status} /></td></tr>) : <tr><td colSpan="6" className="orders-empty">No customer updates sent yet.</td></tr>}</tbody></table></div></section>
}

function Billing({ orders, lastSync, onOpen, onSync }) {
  return <><div className="orders-demo-banner"><Icon name="refresh" /><div><b>Billing sync preview</b><span>Latest simulated check: {lastSync}. Connect a billing provider to refresh live payment records.</span></div></div><div className="orders-metrics three"><Metric label="Paid" value={orders.filter((order) => order.payment === 'Paid').length} note="Synced payment records" icon="check" /><Metric label="Pending" value={orders.filter((order) => order.payment === 'Pending').length} note="Awaiting confirmation" icon="clock" /><Metric label="Refunded" value={orders.filter((order) => order.payment === 'Refunded').length} note="Refund status recorded" icon="undo" /></div><section className="card orders-table-card"><div className="table-wrap"><table className="orders-table"><thead><tr><th>ORDER</th><th>CUSTOMER</th><th>TOTAL</th><th>PAYMENT STATUS</th><th>BILLING SYNC</th><th /></tr></thead><tbody>{orders.map((order) => <tr key={order.id}><td><b>{order.id}</b></td><td>{order.customer}</td><td>{money(orderTotal(order))}</td><td><Status value={order.payment} payment /></td><td>{order.billingSynced ? <Status value="Synced" /> : <span className="orders-muted">Not synced</span>}</td><td className="align-right"><button className="btn small" onClick={() => onSync(order)}>Refresh</button><button className="link-btn" onClick={() => onOpen(order.id)}>Details</button></td></tr>)}</tbody></table></div></section></>
}

function OrderDrawer({ order, products, onClose, onAssign, onUpdate, onAdvance, onShipment, onNotify, onPacking, onSync, onToast }) {
  const navigate = useNavigate()
  const [adding, setAdding] = useState(false)
  const [sku, setSku] = useState(products[0]?.sku || '')
  function changeItem(index, updates) {
    onUpdate({ items: order.items.map((item, i) => i === index ? { ...item, ...updates } : item) })
  }
  function addItem() {
    const product = products.find((item) => item.sku === sku)
    if (!product) return
    onUpdate({ items: [...order.items, { sku: product.sku, name: product.name, qty: 1, price: Number(product.price) }] })
    setAdding(false)
  }
  return <div className="orders-backdrop drawer-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}><aside className="orders-drawer" role="dialog" aria-modal="true" aria-label={'Order ' + order.id}><header className="orders-drawer-head"><div><h2>{order.id} <span>·</span> {order.customer}</h2><p>Created {dateLabel(order.date)} · {order.source}</p></div><button className="orders-close" onClick={onClose} aria-label="Close"><Icon name="close" /></button></header><div className="orders-drawer-body">
    <section className="orders-drawer-section"><div className="orders-section-heading"><div><b>Order progress</b><small>Follow the purchase through delivery</small></div><Status value={order.status} /></div><div className="orders-progress">{stages.map((stage, index) => <div className={index <= stages.indexOf(order.status) ? 'done' : ''} key={stage}><i />{stage}</div>)}</div><div className="orders-actions"><button className="btn primary" onClick={onAdvance}>Advance status <Icon name="arrow" /></button><button className="btn" onClick={onPacking}><Icon name="file" /> Packing list</button></div></section>
    <section className="orders-drawer-section"><div className="orders-section-heading"><div><b>Order line items</b><small>Adjust quantities or products</small></div><button className="link-btn" onClick={() => setAdding(!adding)}>＋ Add item</button></div>{adding ? <div className="orders-add-item"><select className="select" value={sku} onChange={(event) => setSku(event.target.value)}>{products.map((product) => <option key={product.sku} value={product.sku}>{product.name} · {money(product.price)}</option>)}</select><button className="btn small primary" onClick={addItem}>Add</button></div> : null}{order.items.map((item, index) => <div className="orders-line-item" key={item.sku + index}><div><select className="orders-line-product" value={item.sku} aria-label={'Product for line item ' + (index + 1)} onChange={(event) => { const product = products.find((entry) => entry.sku === event.target.value); if (product) changeItem(index, { sku: product.sku, name: product.name, price: Number(product.price) }) }}>{products.map((product) => <option key={product.sku} value={product.sku}>{product.name}</option>)}</select><small>{item.sku} · {money(item.price)} each</small></div><input type="number" min="1" aria-label={'Quantity for ' + item.name} value={item.qty} onChange={(event) => changeItem(index, { qty: Math.max(1, Number(event.target.value) || 1) })} /><strong>{money(item.qty * item.price)}</strong><button className="orders-remove" onClick={() => onUpdate({ items: order.items.filter((_, i) => i !== index) })} aria-label={'Remove ' + item.name}>×</button></div>)}<div className="orders-total"><b>Order total</b><b>{money(orderTotal(order))}</b></div></section>
    <section className="orders-drawer-section"><div className="orders-section-heading"><div><b>Fulfilment assignment</b><small>Owner for picking and packing</small></div></div><select className="select full" value={order.assignee} onChange={(event) => onAssign(event.target.value)}><option value="">Unassigned</option>{team.map((member) => <option key={member}>{member}</option>)}</select></section>
    <section className="orders-drawer-section"><div className="orders-section-heading"><div><b>Shipment</b><small>{order.shipment ? order.shipment.carrier + ' · ' + order.shipment.tracking : 'No tracking details yet'}</small></div>{order.shipment ? <Status value={order.shipment.stage || 'Label created'} /> : null}</div>{order.shipment ? <div className="orders-shipment-box"><span>{order.shipment.carrier} tracking</span><b>{order.shipment.tracking}</b><button className="btn small" onClick={() => { onUpdate({ status: 'Delivered', shipment: { ...order.shipment, stage: 'Delivered', updated: today() } }); onToast('Delivery confirmed.') }}>Mark delivered</button></div> : <button className="btn" onClick={onShipment}><Icon name="plus" /> Create shipment</button>}</section>
    <section className="orders-drawer-section"><div className="orders-section-heading"><div><b>Billing payment</b><small>Billing sync preview</small></div><Status value={order.payment} payment /></div><div className="orders-inline-meta"><span>Billing record</span><b>{order.billingSynced ? 'Synced' : 'Not synced'}</b></div><button className="btn" onClick={onSync}><Icon name="refresh" /> Refresh billing status</button></section>
    <section className="orders-drawer-section"><div className="orders-section-heading"><div><b>Customer</b><small>{order.email}</small></div></div><div className="orders-inline-meta"><span>CRM contact</span><b>{order.sample ? 'Sample order, not in the CRM' : order.contactId ? 'Linked' : order.email ? 'Added when the order is saved' : 'No email, so no link'}</b></div><div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}><button className="btn" onClick={onNotify}><Icon name="send" /> Send customer update</button>{order.contactId ? <button className="btn" onClick={() => navigate('/crm?contact=' + order.contactId)}><Icon name="users" /> Open in CRM</button> : null}</div></section>
  </div></aside></div>
}

function NewOrderModal({ products, campaigns, onClose, onCreate }) {
  const [customer, setCustomer] = useState('')
  const [email, setEmail] = useState('')
  const [source, setSource] = useState('Online store')
  const [payment, setPayment] = useState('Pending')
  const [campaignId, setCampaignId] = useState('')
  const [lines, setLines] = useState([{ sku: products[0]?.sku || '', qty: 1 }])
  const total = lines.reduce((sum, line) => sum + Number(products.find((product) => product.sku === line.sku)?.price || 0) * Number(line.qty || 0), 0)
  return <Overlay title="Create order" subtitle="Add customer details and order line items." onClose={onClose}><form className="orders-form" onSubmit={(event) => { event.preventDefault(); onCreate({ customer, email, source, payment, campaignId, items: lines }) }}><div className="orders-form-grid"><label>Customer name<input value={customer} onChange={(event) => setCustomer(event.target.value)} required placeholder="Taylor Brooks" /></label><label>Customer email<input type="email" value={email} onChange={(event) => setEmail(event.target.value)} required placeholder="name@example.com" /></label><label>Sales channel<select value={source} onChange={(event) => setSource(event.target.value)}><option>Online store</option><option>Wholesale</option><option>Retail</option><option>Manual entry</option></select></label><label>Payment status<select value={payment} onChange={(event) => setPayment(event.target.value)}><option>Pending</option><option>Paid</option></select></label><label className="span-two">Marketing campaign attribution<select value={campaignId} onChange={(event) => setCampaignId(event.target.value)}><option value="">No campaign attribution</option>{campaigns.map((campaign) => <option value={campaign.id} key={campaign.id}>{campaign.name}</option>)}</select></label></div><div className="orders-section-heading"><div><b>Line items</b><small>Choose catalogue products and quantities.</small></div><button className="link-btn" type="button" onClick={() => setLines([...lines, { sku: products[0]?.sku || '', qty: 1 }])}>＋ Add line</button></div>{lines.map((line, index) => <div className="orders-edit-line" key={index}><select value={line.sku} onChange={(event) => setLines(lines.map((item, i) => i === index ? { ...item, sku: event.target.value } : item))}>{products.map((product) => <option value={product.sku} key={product.sku}>{product.name} · {money(product.price)}</option>)}</select><input type="number" min="1" value={line.qty} aria-label="Quantity" onChange={(event) => setLines(lines.map((item, i) => i === index ? { ...item, qty: event.target.value } : item))} /><button className="orders-remove" type="button" onClick={() => setLines(lines.filter((_, i) => i !== index))}>×</button></div>)}<div className="orders-total"><b>Order total</b><b>{money(total)}</b></div><div className="orders-modal-actions"><button className="btn" type="button" onClick={onClose}>Cancel</button><button className="btn primary" type="submit" disabled={!products.length}>Create order</button></div></form></Overlay>
}

function ProductModal({ product, onClose, onSave }) {
  const [values, setValues] = useState(product || { sku: '', name: '', category: '', price: '', stock: '' })
  const change = (key, value) => setValues((current) => ({ ...current, [key]: value }))
  return <Overlay title={product ? 'Edit product' : 'Add product'} subtitle="Update catalogue information and available stock." onClose={onClose}><form className="orders-form" onSubmit={(event) => { event.preventDefault(); onSave(values) }}><div className="orders-form-grid"><label>Product name<input required value={values.name} onChange={(event) => change('name', event.target.value)} /></label><label>SKU<input required readOnly={Boolean(product)} value={values.sku} onChange={(event) => change('sku', event.target.value)} /></label><label>Category<input required value={values.category} onChange={(event) => change('category', event.target.value)} /></label><label>Price (INR ₹)<input required min="0" step=".01" type="number" value={values.price} onChange={(event) => change('price', event.target.value)} /></label><label>Available stock<input required min="0" type="number" value={values.stock} onChange={(event) => change('stock', event.target.value)} /></label></div><div className="orders-modal-actions"><button className="btn" type="button" onClick={onClose}>Cancel</button><button className="btn primary" type="submit">Save product</button></div></form></Overlay>
}

function ShipmentModal({ orders, selectedId, onClose, onCreate }) {
  const [orderId, setOrderId] = useState(selectedId || orders.find((order) => order.status === 'Ready to ship')?.id || orders[0]?.id || '')
  const [carrier, setCarrier] = useState('UPS')
  const [tracking, setTracking] = useState('')
  return <Overlay title="Create shipment" subtitle="Add carrier and tracking details to an order." onClose={onClose}><form className="orders-form" onSubmit={(event) => { event.preventDefault(); onCreate({ orderId, carrier, tracking }) }}><div className="orders-form-grid"><label className="span-two">Order<select required value={orderId} onChange={(event) => setOrderId(event.target.value)}>{orders.map((order) => <option key={order.id} value={order.id}>{order.id} · {order.customer} · {money(orderTotal(order))}</option>)}</select></label><label>Carrier<select value={carrier} onChange={(event) => setCarrier(event.target.value)}><option>UPS</option><option>FedEx</option><option>USPS</option><option>DHL</option></select></label><label>Tracking number<input value={tracking} onChange={(event) => setTracking(event.target.value)} placeholder="Enter tracking number" /></label></div><p className="orders-form-hint">Creating a shipment moves the order to Shipped and adds a customer update.</p><div className="orders-modal-actions"><button className="btn" type="button" onClick={onClose}>Cancel</button><button className="btn primary" type="submit" disabled={!orders.length}>Create shipment</button></div></form></Overlay>
}

function NotifyModal({ orders, onClose, onSend }) {
  const [orderId, setOrderId] = useState(orders[0]?.id || '')
  const [type, setType] = useState('Order confirmation')
  const [channel, setChannel] = useState('Email')
  const order = orders.find((item) => item.id === orderId)
  return <Overlay title="Send customer update" subtitle="Choose an order and notification channel." onClose={onClose}><form className="orders-form" onSubmit={(event) => { event.preventDefault(); if (order) onSend(order, type, channel) }}><div className="orders-form-grid"><label className="span-two">Order<select value={orderId} onChange={(event) => setOrderId(event.target.value)}>{orders.map((item) => <option value={item.id} key={item.id}>{item.id} · {item.customer}</option>)}</select></label><label>Update type<select value={type} onChange={(event) => setType(event.target.value)}>{['Order confirmation', 'Processing update', 'Ready to ship', 'Shipment update', 'Delivery confirmation', 'Custom order update'].map((item) => <option key={item}>{item}</option>)}</select></label><label>Channel<select value={channel} onChange={(event) => setChannel(event.target.value)}><option>Email</option><option>SMS</option></select></label></div>{order ? <p className="orders-form-hint">Update will be recorded for {order.customer} at {order.email}.</p> : <p className="orders-form-hint">Create an order before sending a customer update.</p>}<div className="orders-modal-actions"><button className="btn" type="button" onClick={onClose}>Cancel</button><button className="btn primary" type="submit" disabled={!order}>Send update</button></div></form></Overlay>
}

function PackingModal({ order, onClose }) {
  return <Overlay title={'Packing list · ' + order.id} subtitle={'Prepare items for ' + order.customer + '.'} onClose={onClose} wide><div className="orders-form"><div className="orders-inline-meta"><span>Ship to</span><b>{order.customer} · {order.email}</b></div><div className="orders-inline-meta"><span>Assigned to</span><b>{order.assignee || 'Unassigned'}</b></div><table className="orders-pack-table"><thead><tr><th>PRODUCT / SKU</th><th>QUANTITY</th><th>PICKED</th></tr></thead><tbody>{order.items.map((item, index) => <tr key={item.sku + index}><td>{item.name}<small>{item.sku}</small></td><td>{item.qty}</td><td>□</td></tr>)}</tbody></table><div className="orders-total"><b>Total units</b><b>{orderUnits(order)}</b></div><div className="orders-modal-actions"><button className="btn" onClick={onClose}>Close</button><button className="btn primary" onClick={() => window.print()}><Icon name="file" /> Print packing list</button></div></div></Overlay>
}
