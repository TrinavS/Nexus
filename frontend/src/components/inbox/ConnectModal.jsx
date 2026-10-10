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
    ? `curl -X POST '${setup.webhookUrl}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"channel":"email","from":"alex@example.com","name":"Alex","subject":"Hello","message":"I have a question."}'`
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
          Connected channels deliver inbound messages to this webhook. Keep the URL secret because anyone with it can add messages. Email replies use SMTP when configured. WhatsApp and Facebook Messenger are paused.
        </p>
        {error ? <div className="notice">Couldn’t load the setup details: {error}</div> : null}
        {setup ? (
          <>
            <div className="wb-field">
              <label>OUTBOUND EMAIL (SMTP)</label>
              <div className="ib-fields">
                <div>
                  <code>{setup.emailTransport?.configured ? 'Ready' : 'Not configured'}</code>
                  <span>{setup.emailTransport?.message}</span>
                </div>
                {setup.emailTransport?.configured ? (
                  <div>
                    <code>{setup.emailTransport.from}</code>
                    <span>{setup.emailTransport.host}:{setup.emailTransport.port} · {setup.emailTransport.security}</span>
                  </div>
                ) : null}
                {!setup.emailTransport?.smtpConfigured ? (
                  <div>
                    <code>Backend environment</code>
                    <span>Set SMTP_HOST, SMTP_FROM, and the SMTP port/security settings in the root .env file. Add SMTP_USERNAME and SMTP_PASSWORD if your server requires authentication, then restart the backend.</span>
                  </div>
                ) : null}
                {setup.emailTransport?.smtpConfigured && !setup.emailTransport?.channelEnabled ? (
                  <div>
                    <code>Email connector</code>
                    <span>Switch Email on in Integrations to enable inbox replies.</span>
                  </div>
                ) : null}
              </div>
            </div>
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
              {setup.pausedChannels?.length ? <small className="card-sub">Paused channels: {setup.pausedChannels.map((id) => id === 'messenger' ? 'Facebook Messenger' : id).join(', ')}.</small> : null}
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
