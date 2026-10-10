import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import LoadState from '../ui/LoadState'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { statusClass } from './invFormat'
import SupplierFormModal from './SupplierFormModal'

export default function Suppliers() {
  const toast = useToast()
  const [status, setStatus] = useState('active')
  const [editing, setEditing] = useState(null)

  const { data, loading, error } = useApi('/api/inventory/suppliers?' + new URLSearchParams(status === 'all' ? { status: 'all' } : { status }))
  const suppliers = data?.suppliers ?? []

  const changed = () => window.dispatchEvent(new Event('nexus:changed'))

  async function saveSupplier(body) {
    if (editing.id) {
      await api(`/api/inventory/suppliers/${editing.id}`, { method: 'PUT', body: JSON.stringify(body) })
      toast(`Updated ${body.name}.`)
    } else {
      await api('/api/inventory/suppliers', { method: 'POST', body: JSON.stringify(body) })
      toast(`Added ${body.name}.`)
    }
    setEditing(null)
    changed()
  }

  async function deactivate(s) {
    if (!window.confirm(`Deactivate ${s.name}?`)) return
    try {
      await api(`/api/inventory/suppliers/${s.id}`, { method: 'DELETE' })
      toast(`${s.name} deactivated.`)
      changed()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <div className="inv-bar">
        <div className="inv-seg">
          <button className={status === 'active' ? 'on' : ''} onClick={() => setStatus('active')}>Active</button>
          <button className={status === 'all' ? 'on' : ''} onClick={() => setStatus('all')}>All</button>
        </div>
        <span className="spacer" />
        <button className="btn primary" onClick={() => setEditing({})}>
          <Icon name="plus" /> Add supplier
        </button>
      </div>

      <LoadState loading={loading} error={error}>
        <section className="card" style={{ padding: 14 }}>
          <div className="table-wrap">
            <table className="inv-table">
              <thead>
                <tr>
                  <th>SUPPLIER</th>
                  <th className="hide-sm">CONTACT</th>
                  <th className="hide-sm">EMAIL</th>
                  <th className="hide-sm">PHONE</th>
                  <th>LEAD TIME</th>
                  <th className="hide-sm">TERMS</th>
                  <th>STATUS</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {suppliers.length === 0 ? (
                  <tr>
                    <td colSpan={8} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>No suppliers yet.</td>
                  </tr>
                ) : null}
                {suppliers.map((s) => (
                  <tr className="row" key={s.id}>
                    <td><b style={{ color: 'var(--ink)' }}>{s.name}</b></td>
                    <td className="hide-sm">{s.contactName || <span className="inv-muted">—</span>}</td>
                    <td className="hide-sm">{s.email || <span className="inv-muted">—</span>}</td>
                    <td className="hide-sm">{s.phone || <span className="inv-muted">—</span>}</td>
                    <td>{s.leadTimeDays} days</td>
                    <td className="hide-sm">{s.paymentTerms}</td>
                    <td><span className={`inv-pill ${statusClass(s.status)}`}>{s.status}</span></td>
                    <td>
                      <div className="inv-actions">
                        <button className="btn small" title="Edit" onClick={() => setEditing(s)}><Icon name="edit" size={14} /></button>
                        <button className="btn small" title="Deactivate" onClick={() => deactivate(s)}><Icon name="trash" size={14} /></button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </LoadState>

      {editing ? <SupplierFormModal supplier={editing.id ? editing : null} onClose={() => setEditing(null)} onSave={saveSupplier} /> : null}
    </>
  )
}
