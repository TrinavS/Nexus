import { useEffect, useState } from 'react'

export default function TestRunModal({ trigger, sample, dirty, busy, onRun, onClose }) {
  const [text, setText] = useState(JSON.stringify(sample, null, 2))
  const [error, setError] = useState('')

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && !busy && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose, busy])

  function go() {
    try {
      const payload = text.trim() ? JSON.parse(text) : {}
      if (payload === null || typeof payload !== 'object' || Array.isArray(payload)) throw new Error('It must be a JSON object, like {"name": "Ada"}.')
      setError('')
      onRun(payload)
    } catch (e) {
      setError('That isn’t valid JSON: ' + e.message)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="au-test-title">
        <h2 id="au-test-title">Test run</h2>
        <p>
          Runs the saved steps now, for real: contacts are created, emails are recorded and notifications are sent. {dirty ? 'Your unsaved changes are saved first. ' : ''}
          {trigger.type === 'event' ? 'This is the data the event would carry. Change it to try other cases.' : 'Optional data the steps can read as {{trigger.…}}.'}
        </p>
        <div className="config-field">
          <label htmlFor="au-test-json">TRIGGER DATA (JSON)</label>
          <textarea id="au-test-json" className="au-json" value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
          {error ? <div className="config-help" style={{ color: '#b42318' }}>{error}</div> : null}
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button className="btn primary" onClick={go} disabled={busy}>
            {busy ? 'Starting…' : 'Run now'}
          </button>
        </div>
      </section>
    </div>
  )
}
