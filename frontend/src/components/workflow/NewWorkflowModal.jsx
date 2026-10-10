import { useEffect, useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { TYPES } from './nodeTypes'

const tone = { approval: 'o', condition: 'o', action: 'g', trigger: 'b' }

export default function NewWorkflowModal({ onClose, onCreated }) {
  const toast = useToast()
  const { data } = useApi('/api/workflows/templates')
  const [picked, setPicked] = useState('lead')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const templates = data?.templates ?? []
  const current = templates.find((t) => t.id === picked)

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  async function create() {
    setBusy(true)
    try {
      const wf = await api('/api/workflows/', { method: 'POST', body: JSON.stringify({ template: picked, name: name.trim() || current.name }) })
      onCreated(wf)
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="wf-new-title">
        <h2 id="wf-new-title">New workflow</h2>
        <p>Start from a template. You can change every step afterwards.</p>
        <div className="wf-tpls">
          {templates.map((t) => (
            <button key={t.id} className={'wf-tpl' + (picked === t.id ? ' on' : '')} onClick={() => setPicked(t.id)} aria-pressed={picked === t.id}>
              <b>{t.name}</b>
              <span>{t.description}</span>
              <span className="wf-flow">
                {t.types.map((ty, i) => (
                  <i key={i} className={tone[ty] || ''} title={TYPES[ty].label}>
                    <Icon name={TYPES[ty].icon} />
                  </i>
                ))}
              </span>
            </button>
          ))}
        </div>
        <div className="config-field">
          <label htmlFor="wf-new-name">NAME</label>
          <input id="wf-new-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder={current?.name ?? ''} />
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !current} onClick={create}>
            Create workflow
          </button>
        </div>
      </section>
    </div>
  )
}
