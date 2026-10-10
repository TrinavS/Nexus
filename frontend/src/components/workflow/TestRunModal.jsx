import { useEffect, useState } from 'react'

const PRESETS = [
  { label: '22% discount · needs review', company: 'Juniper Labs', from: 'priya@juniper.example', message: 'Hi, we’d like 22% off our annual renewal.' },
  { label: '10% discount · no review', company: 'Northstar Studio', from: 'lena@northstar.example', message: 'Could we get 10% off if we renew for two years?' },
  { label: 'Pricing question', company: 'Rossi Logistics', from: 'marco@rossi.example', message: 'What does the Starter plan include, and what does it cost?' },
  { label: 'New prospect', company: 'Brand New Co', from: 'hello@brandnew.example', message: 'We’re comparing tools like yours. Could you send pricing?' },
]

export default function TestRunModal({ dirty, busy, onRun, onClose }) {
  const [form, setForm] = useState(PRESETS[0])

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="wf-test-title">
        <h2 id="wf-test-title">Test run</h2>
        <p>Send a sample inquiry through the workflow. Nothing leaves this workspace. {dirty ? 'Your unsaved changes will be saved first.' : ''}</p>
        <div className="wf-presets">
          {PRESETS.map((p) => (
            <button key={p.label} className="suggest-chip" onClick={() => setForm(p)}>
              {p.label}
            </button>
          ))}
        </div>
        <div className="config-field">
          <label htmlFor="t-company">COMPANY</label>
          <input id="t-company" value={form.company} maxLength={80} onChange={(e) => setForm({ ...form, company: e.target.value })} />
        </div>
        <div className="config-field">
          <label htmlFor="t-from">FROM (OPTIONAL)</label>
          <input id="t-from" value={form.from} maxLength={120} onChange={(e) => setForm({ ...form, from: e.target.value })} />
        </div>
        <div className="config-field">
          <label htmlFor="t-message">MESSAGE</label>
          <textarea id="t-message" value={form.message} maxLength={1000} onChange={(e) => setForm({ ...form, message: e.target.value })} />
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !form.company.trim() || !form.message.trim()} onClick={() => onRun(form)}>
            {busy ? 'Starting…' : 'Run test'}
          </button>
        </div>
      </section>
    </div>
  )
}
