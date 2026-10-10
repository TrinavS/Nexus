import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'

export default function ConnectModal({ onClose }) {
  const toast = useToast()
  const navigate = useNavigate()
  const { data, error } = useApi('/api/inbox/setup')
  const [rotated, setRotated] = useState(null)
  const setup = rotated ?? data

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  const sample = setup
    ? `curl -X POST '${setup.webhookUrl}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"channel":"whatsapp","from":"+14155550100","name":"Alex","message":"Hello"}'`
    : ''

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text)
      toast('Copied.')
    } catch {
      toast('Copy failed. Select the text and copy it by hand.')
    }
  }

  async function rotate() {
    if (!window.confirm('Generate a new secret URL? Anything still using the old one stops working.')) return
    try {
      setRotated(await api('/api/inbox/setup/rotate', { method: 'POST' }))
      toast('New webhook URL created.')
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal wf-modal" role="dialog" aria-modal="true" aria-labelledby="ib-conn-title">
        <h2 id="ib-conn-title">Connect channels</h2>
        <p>
          Email, WhatsApp, website chat and social messaging all deliver into the inbox the same way: your channel provider calls this URL whenever a customer writes in. Keep it secret, anyone with it can add messages.
          Replies you send are simulated for now, nothing leaves Nexus.
        </p>
        {error ? <div className="notice">Couldn’t load the setup details: {error}</div> : null}
        {setup ? (
          <>
            <div className="wb-field">
              <label>WEBHOOK URL (POST, JSON)</label>
              <div className="wb-link">
                <code>{setup.webhookUrl}</code>
                <button className="btn small" onClick={() => copy(setup.webhookUrl)}>
                  <Icon name="copy" /> Copy
                </button>
              </div>
            </div>
            <div className="wb-field">
              <label>FIELDS</label>
              <div className="ib-fields">
                {setup.fields.map((f) => (
                  <div key={f.name}>
                    <code>{f.name}</code>
                    <span>
                      {f.note}
                      {f.required ? ' · required' : ''}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <div className="wb-field">
              <label>TRY IT FROM A TERMINAL</label>
              <pre className="ib-code">{sample}</pre>
              <button className="btn small" onClick={() => copy(sample)}>
                <Icon name="copy" /> Copy command
              </button>
            </div>
          </>
        ) : null}
        <div className="modal-actions" style={{ justifyContent: 'space-between' }}>
          <span style={{ display: 'flex', gap: 8 }}>
            <button className="btn" onClick={rotate} disabled={!setup}>
              <Icon name="refresh" /> New secret URL
            </button>
            <button className="btn" onClick={() => navigate('/integrations')}>
              <Icon name="plug" /> Switch channels on or off
            </button>
          </span>
          <button className="btn primary" onClick={onClose}>
            Done
          </button>
        </div>
      </section>
    </div>
  )
}
