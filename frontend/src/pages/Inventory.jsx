import { useMemo, useState } from 'react'
import { api } from '../api'
import { useApi } from '../hooks/useApi'
import { useToast } from '../context/toast'
import Icon from '../icons/Icon'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import LoadState from '../components/ui/LoadState'

const reasons = ['Received', 'Damaged', 'Return', 'Cycle count', 'Other']
const number = (value) => new Intl.NumberFormat().format(Number(value) || 0)
const date = (value) => value ? new Date(value).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '—'

function Modal({ title, subtitle, close, children }) {
  return <div className="inv-backdrop" onMouseDown={(event) => event.target === event.currentTarget && close()}><section className="inv-modal" role="dialog" aria-modal="true" aria-label={title}>
    <header className="inv-modal-head"><div><h2>{title}</h2><p>{subtitle}</p></div><button className="inv-icon-button" onClick={close} aria-label="Close"><Icon name="close" /></button></header>{children}
  </section></div>
}

export default function Inventory() {
  const toast = useToast()
  const { data: summary, loading, error } = useApi('/api/inventory/summary', { until: () => false, intervalMs: 10000 })
  const { data: stockData } = useApi('/api/inventory/stock', { until: () => false, intervalMs: 10000 })
  const { data: movementData } = useApi('/api/inventory/movements?limit=100', { until: () => false, intervalMs: 10000 })
  const [tab, setTab] = useState('stock')
  const [query, setQuery] = useState('')
  const [location, setLocation] = useState('all')
  const [lowOnly, setLowOnly] = useState(false)
  const [modal, setModal] = useState('')
  const [busy, setBusy] = useState(false)

  const rows = useMemo(() => (stockData || []).filter((row) => {
    const matches = `${row.sku} ${row.product} ${row.category} ${row.location}`.toLowerCase().includes(query.toLowerCase())
    return matches && (location === 'all' || String(row.locationId) === location) && (!lowOnly || row.low)
  }), [stockData, query, location, lowOnly])

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    const form = new FormData(event.currentTarget)
    const payload = Object.fromEntries(form.entries())
    try {
      if (modal === 'adjust') {
        payload.locationId = Number(payload.locationId)
        payload.quantityChange = Number(payload.quantityChange)
        await api('/api/inventory/adjustments', { method: 'POST', body: JSON.stringify(payload) })
        toast('Stock adjustment recorded')
      } else if (modal === 'transfer') {
        payload.fromLocationId = Number(payload.fromLocationId)
        payload.toLocationId = Number(payload.toLocationId)
        payload.quantity = Number(payload.quantity)
        await api('/api/inventory/transfers', { method: 'POST', body: JSON.stringify(payload) })
        toast('Stock transfer recorded')
      } else if (modal === 'location') {
        await api('/api/inventory/locations', { method: 'POST', body: JSON.stringify(payload) })
        toast('Warehouse location added')
      } else if (modal === 'reorder') {
        payload.locationId = Number(payload.locationId)
        payload.reorderPoint = Number(payload.reorderPoint)
        await api(`/api/inventory/balances/${encodeURIComponent(payload.sku)}/reorder-point`, { method: 'PATCH', body: JSON.stringify(payload) })
        toast('Low-stock threshold updated')
      }
      setModal('')
      window.dispatchEvent(new Event('nexus:changed'))
    } catch (err) {
      toast(err.message || 'Could not save inventory change')
    } finally { setBusy(false) }
  }

  function openReorder(row) {
    setModal(`reorder:${row.sku}:${row.locationId}:${row.reorderPoint}`)
  }
  const modalParts = modal.split(':')
  const reorder = modalParts[0] === 'reorder' ? modalParts : null
  const activeModal = modalParts[0]
  const locations = summary?.locations || []
  const products = [...new Map((stockData || []).map((row) => [row.sku, row])).values()]

  return <div className="page inv-page">
    <PageHeading eyebrow="OPERATIONS" title="Inventory & warehouses" desc="Track stock across locations, record changes, and catch low inventory early.">
      <button className="btn btn-secondary" onClick={() => setModal('location')}><Icon name="plus" /> Add warehouse</button>
      <button className="btn btn-primary" onClick={() => setModal('adjust')}><Icon name="plus" /> Adjust stock</button>
    </PageHeading>
    <LoadState loading={loading} error={error}>{summary && <>
      <div className="inv-metrics">
        <Metric label="Total units" value={number(summary.totalUnits)} note="Across active warehouses" icon="inventory" />
        <Metric label="Tracked SKUs" value={number(summary.trackedSkus)} note="Products in the catalog" icon="file" />
        <Metric label="Warehouse locations" value={number(summary.locationCount)} note="Active stock locations" icon="grid" />
        <Metric label="Low-stock alerts" value={number(summary.lowStockCount)} note="At or below reorder point" icon="bell" />
      </div>
      <section className="inv-warehouse-strip card">
        <div className="inv-strip-heading"><div><b>Warehouse locations</b><small>Balances are tracked separately at each location.</small></div><button className="inv-link" onClick={() => setModal('location')}>Add location <Icon name="arrow" /></button></div>
        <div className="inv-locations">{locations.map((item) => <button key={item.id} className={'inv-location' + (location === String(item.id) ? ' selected' : '')} onClick={() => setLocation(location === String(item.id) ? 'all' : String(item.id))}>
          <span className="inv-location-icon"><Icon name="inventory" /></span><span><b>{item.name}</b><small>{item.code}{item.address ? ` · ${item.address}` : ''}</small></span><Icon name="arrow" />
        </button>)}</div>
      </section>
      <div className="inv-tabs" role="tablist"><button className={tab === 'stock' ? 'active' : ''} onClick={() => setTab('stock')}>Stock overview</button><button className={tab === 'activity' ? 'active' : ''} onClick={() => setTab('activity')}>Movement history</button></div>
      {tab === 'stock' ? <>
        {!!summary.alerts?.length && <section className="inv-alerts card"><div className="inv-section-title"><span className="inv-alert-mark"><Icon name="bell" /></span><div><b>Needs replenishment</b><small>{summary.alerts.length} location-level stock threshold{summary.alerts.length === 1 ? '' : 's'} reached</small></div><button onClick={() => { setLowOnly(!lowOnly); setLocation('all') }}>{lowOnly ? 'Show all stock' : 'View low stock'}</button></div>
          <div className="inv-alert-list">{summary.alerts.slice(0, 4).map((alert) => <div key={`${alert.sku}-${alert.locationId}`}><span><b>{alert.product}</b><small>{alert.sku} · {alert.location}</small></span><strong>{alert.quantity} <small>left</small></strong><span className="inv-reorder-note">Reorder at {alert.reorderPoint}</span></div>)}</div>
        </section>}
        <section className="inv-table-card card"><div className="inv-toolbar"><div className="inv-search"><Icon name="search" /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search SKU, product, or warehouse" /></div><select aria-label="Filter by location" value={location} onChange={(event) => setLocation(event.target.value)}><option value="all">All warehouses</option>{locations.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select><label className="inv-low-toggle"><input type="checkbox" checked={lowOnly} onChange={(event) => setLowOnly(event.target.checked)} /> Low stock only</label></div>
          <div className="inv-table-wrap"><table className="inv-table"><thead><tr><th>PRODUCT</th><th>WAREHOUSE</th><th>ON HAND</th><th>REORDER POINT</th><th>LAST UPDATED</th><th /></tr></thead><tbody>{rows.map((row) => <tr key={`${row.sku}-${row.locationId}`}><td><b>{row.product}</b><small>{row.sku} · {row.category}</small></td><td>{row.location}</td><td><span className={row.low ? 'inv-qty low' : 'inv-qty'}>{number(row.quantity)} <small>units</small></span>{row.low && <em className="inv-low-pill">Low</em>}</td><td>{number(row.reorderPoint)} <button className="inv-edit" onClick={() => openReorder(row)}>Edit</button></td><td>{row.updatedAgo}</td><td className="inv-row-actions"><button title="Adjust stock" onClick={() => setModal(`adjust:${row.sku}:${row.locationId}`)}><Icon name="plus" /></button><button title="Transfer stock" onClick={() => setModal(`transfer:${row.sku}:${row.locationId}`)}><Icon name="arrow" /></button></td></tr>)}{!rows.length && <tr><td colSpan="6" className="inv-empty">No inventory matches these filters.</td></tr>}</tbody></table></div>
          <footer className="inv-table-footer">Showing {rows.length} location balances · Changes sync with the Orders product catalog</footer>
        </section>
      </> : <section className="inv-table-card card"><div className="inv-history-head"><div><b>Stock movement history</b><small>Adjustments, transfers, and catalog stock changes.</small></div><select aria-label="Filter movement history by location" value={location} onChange={(event) => setLocation(event.target.value)}><option value="all">All warehouses</option>{locations.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></div><div className="inv-table-wrap"><table className="inv-table inv-history-table"><thead><tr><th>WHEN</th><th>PRODUCT</th><th>WAREHOUSE</th><th>CHANGE</th><th>REASON / REFERENCE</th><th>RECORDED BY</th></tr></thead><tbody>{(movementData || []).filter((item) => location === 'all' || String(item.locationId) === location).map((item) => <tr key={item.id}><td>{date(item.createdAt)}</td><td><b>{item.product}</b><small>{item.sku}</small></td><td>{item.location}</td><td><span className={item.delta > 0 ? 'inv-delta positive' : 'inv-delta'}>{item.delta > 0 ? '+' : ''}{number(item.delta)}</span><small>{number(item.quantityAfter)} remaining</small></td><td><b>{item.reason}</b><small>{item.reference || item.note || '—'}</small></td><td>{item.actor}</td></tr>)}{!movementData?.length && <tr><td colSpan="6" className="inv-empty">No stock movements recorded yet.</td></tr>}</tbody></table></div></section>}
    </>}</LoadState>
    {activeModal && <Modal close={() => setModal('')} title={activeModal === 'adjust' ? 'Adjust stock' : activeModal === 'transfer' ? 'Transfer stock' : activeModal === 'location' ? 'Add warehouse location' : 'Set reorder point'} subtitle={activeModal === 'adjust' ? 'Record a received shipment, return, damage, or count correction.' : activeModal === 'transfer' ? 'Move units between warehouse locations. Total stock stays the same.' : activeModal === 'location' ? 'Create a location for tracking inventory balances.' : 'Choose the quantity that should trigger a low-stock alert.'}>
      <form className="inv-form" onSubmit={submit}>
        {activeModal === 'location' ? <div className="inv-form-grid"><label>Location name<input name="name" required maxLength="80" placeholder="West Coast Warehouse" /></label><label>Location code<input name="code" required maxLength="16" placeholder="WEST" /></label><label className="span-two">Address<input name="address" maxLength="200" placeholder="City, region (optional)" /></label></div> : activeModal === 'reorder' ? <div className="inv-form-grid"><input type="hidden" name="sku" value={reorder?.[1] || ''} /><label>Product<input readOnly value={reorder?.[1] || ''} /></label><label>Warehouse<input readOnly value={locations.find((item) => String(item.id) === reorder?.[2])?.name || ''} /></label><input type="hidden" name="locationId" value={reorder?.[2] || ''} /><label>Alert when stock is at or below<input type="number" name="reorderPoint" min="0" max="1000000" required defaultValue={reorder?.[3] || 0} /></label></div> : <div className="inv-form-grid"><label>Product<select name="sku" required defaultValue={modal.split(':')[1] || ''}><option value="" disabled>Select product</option>{products.map((item) => <option key={item.sku} value={item.sku}>{item.product} · {item.sku}</option>)}</select></label>{activeModal === 'adjust' ? <label>Warehouse<select name="locationId" required defaultValue={modal.split(':')[2] || ''}><option value="" disabled>Select warehouse</option>{locations.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label> : <><label>From warehouse<select name="fromLocationId" required defaultValue={modal.split(':')[2] || ''}><option value="" disabled>Select source</option>{locations.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label><label>To warehouse<select name="toLocationId" required><option value="" disabled>Select destination</option>{locations.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label></>}
          <label>{activeModal === 'adjust' ? 'Quantity change (+ receive · − remove)' : 'Units to transfer'}<input type="number" name={activeModal === 'adjust' ? 'quantityChange' : 'quantity'} required min={activeModal === 'adjust' ? '-1000000' : '1'} max="1000000" step="1" placeholder={activeModal === 'adjust' ? 'e.g. 24 or -3' : 'e.g. 10'} /></label>{activeModal === 'adjust' && <label>Reason<select name="reason" required>{reasons.map((reason) => <option key={reason}>{reason}</option>)}</select></label>}
          <label>Reference<input name="reference" maxLength="80" placeholder="PO, return, or transfer reference" /></label><label className="span-two">Note<input name="note" maxLength="400" placeholder="Optional details" /></label></div>}
        <div className="inv-form-actions"><button type="button" className="btn btn-secondary" onClick={() => setModal('')}>Cancel</button><button disabled={busy} className="btn btn-primary">{busy ? 'Saving…' : activeModal === 'adjust' ? 'Save adjustment' : activeModal === 'transfer' ? 'Transfer units' : activeModal === 'location' ? 'Add warehouse' : 'Save threshold'}</button></div>
      </form>
    </Modal>}
  </div>
}
