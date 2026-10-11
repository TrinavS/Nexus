import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useToast } from '../../context/toast'
import { useAudiencePreview } from '../../hooks/useAudiencePreview'
import AudienceEditor from './AudienceEditor'

export default function NewCampaignModal({ onClose, onCreated }) {
  const toast = useToast()
  const [name, setName] = useState('')
  const [goal, setGoal] = useState('')
  const [emails, setEmails] = useState(3)
  const [audience, setAudience] = useState({ stages: ['New lead', 'Qualified'], owner: '', excludeActive: true })
  const [busy, setBusy] = useState(false)
  const preview = useAudiencePreview(audience)

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && !busy && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose, busy])

  async function create() {
    setBusy(true)
    try {
      const c = await api('/api/marketing/campaigns', { method: 'POST', body: JSON.stringify({ name, goal, emails, audience }) })
      toast(`Created ${c.steps.length} email${c.steps.length === 1 ? '' : 's'} from a safe template (${c.draftedBy}). Review them before launching.`)
      onCreated(c)
    } catch (e) {
      toast(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="mk-new-title" style={{ maxHeight: '92vh', overflow: 'auto' }}>
        <h2 id="mk-new-title">New campaign</h2>
        <p>Say what you want to achieve and who it’s for. Nexus drafts the emails in your brand voice, and you edit them before anything is sent.</p>
        <div className="mk-field" style={{ marginTop: 0 }}>
          <label htmlFor="mk-name">CAMPAIGN NAME</label>
          <input id="mk-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="e.g. Autumn product update" autoFocus />
        </div>
        <div className="mk-field">
          <label htmlFor="mk-goal">GOAL</label>
          <textarea id="mk-goal" value={goal} maxLength={300} style={{ minHeight: 70 }} onChange={(e) => setGoal(e.target.value)} placeholder="e.g. invite qualified leads to see our new reporting dashboard" />
        </div>
        <div className="mk-field" style={{ maxWidth: 220 }}>
          <label htmlFor="mk-n">NUMBER OF EMAILS</label>
          <select id="mk-n" value={emails} onChange={(e) => setEmails(Number(e.target.value))}>
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {n} {n === 1 ? 'email (one-off)' : 'emails (drip sequence)'}
              </option>
            ))}
          </select>
        </div>
        <div className="mk-field">
          <label>WHO RECEIVES IT</label>
          <AudienceEditor audience={audience} editable onChange={setAudience} preview={preview} />
        </div>
        <div className="modal-actions">
          <button className="btn" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !name.trim() || !goal.trim()} onClick={create}>
            {busy ? 'Writing the emails… this can take a minute' : 'Draft the emails'}
          </button>
        </div>
      </section>
    </div>
  )
}
