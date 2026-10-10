import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

function AddSourceModal({ onClose, onSaved }) {
  const toast = useToast()
  const [name, setName] = useState('')
  const [content, setContent] = useState('')
  const [busy, setBusy] = useState(false)

  async function save() {
    setBusy(true)
    try {
      await api('/api/knowledge', { method: 'POST', body: JSON.stringify({ name, content }) })
      toast('Added “' + name.trim() + '”. Nexus can answer from it now.')
      onSaved()
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="ks-title">
        <h2 id="ks-title">Add a knowledge source</h2>
        <p>Paste a policy, playbook or guideline. Agents use it when they answer questions and write messages.</p>
        <div className="config-field">
          <label>NAME</label>
          <input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="e.g. Shipping policy" />
        </div>
        <div className="config-field">
          <label>CONTENT</label>
          <textarea
            value={content}
            maxLength={4000}
            onChange={(e) => setContent(e.target.value)}
            style={{ height: 130 }}
            placeholder="Orders ship within 3 business days…"
          />
          <div className="config-help">{content.length} / 4,000 characters</div>
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !name.trim() || !content.trim()} onClick={save}>
            Add source
          </button>
        </div>
      </section>
    </div>
  )
}

export default function Knowledge() {
  const toast = useToast()
  const navigate = useNavigate()
  const { data, loading, error } = useApi('/api/knowledge')
  const [search, setSearch] = useState('')
  const [adding, setAdding] = useState(false)

  const q = search.trim().toLowerCase()
  const sources = (data?.sources ?? []).filter((s) => !q || (s.name + ' ' + s.content).toLowerCase().includes(q))

  async function remove(source) {
    if (!window.confirm(`Delete “${source.name}”? Agents will stop using it.`)) return
    try {
      await api('/api/knowledge/' + source.id, { method: 'DELETE' })
      toast('Deleted “' + source.name + '”.')
      window.dispatchEvent(new Event('nexus:changed'))
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="TEAM CONTEXT"
        title="Knowledge base"
        desc="Approved business context. Nexus answers policy questions from these sources and writes in your voice."
      >
        <button className="btn primary" onClick={() => setAdding(true)}>
          <Icon name="plus" /> Add source
        </button>
      </PageHeading>
      <div className="toolbar">
        <label className="filter-search">
          <Icon name="search" size={14} />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search sources…" />
        </label>
        <button className="btn" onClick={() => navigate('/command')}>
          <Icon name="spark" /> Ask Nexus a question
        </button>
      </div>
      <LoadState loading={loading} error={error}>
        <div className="knowledge-grid">
          {sources.length === 0 ? (
            <div style={{ color: '#9097a5', fontSize: 11 }}>{q ? 'No sources match that search.' : 'No sources yet. Add one to get started.'}</div>
          ) : null}
          {sources.map((x) => (
            <article className="card knowledge-card" key={x.id}>
              <span className="agent-icon">
                <Icon name={x.icon} />
              </span>
              <h3>{x.name}</h3>
              <p>{x.desc}</p>
              <div className="card-sub" style={{ marginTop: 11, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span>{x.status}</span>
                <button className="link-btn" onClick={() => remove(x)}>
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      </LoadState>
      {adding ? (
        <AddSourceModal
          onClose={() => setAdding(false)}
          onSaved={() => {
            setAdding(false)
            window.dispatchEvent(new Event('nexus:changed'))
          }}
        />
      ) : null}
    </>
  )
}
