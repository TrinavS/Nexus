import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'

export default function TriggerPanel({ workflow, onRotated }) {
  const toast = useToast()
  const [reveal, setReveal] = useState(false)
  const url = `${window.location.origin}/api/workflows/${workflow.id}/trigger`
  const token = workflow.webhookToken
  const shown = reveal ? token : token.slice(0, 4) + '•'.repeat(18)
  const curl = `curl -X POST ${url} \\
  -H "Content-Type: application/json" \\
  -H "X-Webhook-Token: ${reveal ? token : '<your token>'}" \\
  -d '{"company": "Juniper Labs", "from": "priya@juniper.example",
       "message": "Hi, can we get 22% off our renewal?"}'`

  const copy = async (text, what) => {
    try {
      await navigator.clipboard.writeText(text)
      toast(what + ' copied.')
    } catch {
      toast('Couldn’t copy. Select the text and copy it manually.')
    }
  }

  async function rotate() {
    if (!window.confirm('Generate a new token? Anything using the old one will stop working.')) return
    try {
      await api(`/api/workflows/${workflow.id}/rotate-token`, { method: 'POST' })
      onRotated()
      toast('New token generated.')
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <section className="card wf-panel">
      <h2>Start this workflow from another system</h2>
      <p>
        Send an inquiry to the webhook and a run starts automatically. It only works while the workflow is <b>Active</b> and the request carries
        the secret token.
      </p>
      {workflow.status !== 'Active' ? (
        <div className="wf-problems">
          <strong>This workflow is a Draft</strong>Switch it to Active (top right) to accept webhook requests. Test runs always work.
        </div>
      ) : null}

      <span className="wf-label">WEBHOOK URL</span>
      <div className="wf-field-row">
        <code>POST {url}</code>
        <button className="btn small" onClick={() => copy(url, 'URL')}>
          <Icon name="copy" /> Copy
        </button>
      </div>

      <span className="wf-label">SECRET TOKEN (SENT AS THE X-WEBHOOK-TOKEN HEADER)</span>
      <div className="wf-field-row">
        <code>{shown}</code>
        <button className="btn small" onClick={() => setReveal((r) => !r)}>
          <Icon name="eye" /> {reveal ? 'Hide' : 'Reveal'}
        </button>
        <button className="btn small" onClick={() => copy(token, 'Token')}>
          <Icon name="copy" /> Copy
        </button>
        <button className="btn small danger" onClick={rotate}>
          <Icon name="refresh" /> Rotate
        </button>
      </div>

      <span className="wf-label">EXAMPLE</span>
      <pre className="wf-code">{curl}</pre>
      <div className="config-help" style={{ marginTop: 8, fontSize: 10 }}>
        The request needs <code>company</code> and <code>message</code>; <code>from</code> is optional. Runs started this way appear as “Webhook” and still
        stop for approval when a policy requires it.
      </div>
    </section>
  )
}
