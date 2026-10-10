import { useState } from 'react'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'

export default function TriggerSetup({ wf, trigger, onChanged }) {
  const toast = useToast()
  const [reveal, setReveal] = useState(false)
  const url = `${window.location.origin}/api/workflows/${wf.id}/trigger`
  const token = wf.webhookToken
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
      await api(`/api/workflows/${wf.id}/rotate-token`, { method: 'POST' })
      onChanged()
      toast('New token generated.')
    } catch (e) {
      toast(e.message)
    }
  }
  const curl = `curl -X POST ${url} \\\n  -H "Content-Type: application/json" \\\n  -H "X-Webhook-Token: ${reveal ? token : '<your token>'}" \\\n  -d '{"name": "Ada", "email": "ada@example.org"}'`

  return (
    <section className="card wf-panel">
      <h2>How this automation starts</h2>
      {trigger.type === 'event' ? <p>It starts by itself when the event happens, while the automation is <b>Active</b>. Choose the event on the Design tab (click the trigger at the top).</p> : null}
      {trigger.type === 'schedule' ? (
        <p>
          It starts on its schedule while <b>Active</b>.{wf.status === 'Active' && wf.nextRun ? <> Next run: <b>{wf.nextRun}</b>.</> : ' Activate it to start the schedule.'} A background scheduler checks every few seconds,
          so there is nothing to keep open.
        </p>
      ) : null}
      {trigger.type === 'manual' ? <p>It only runs when you press “Test run”. Change the trigger on the Design tab to start it automatically.</p> : null}
      {trigger.type === 'webhook' ? (
        <>
          <p>Another system starts it by sending JSON to the address below with the secret token. Everything in the JSON is available to the steps as <code>{'{{trigger.…}}'}</code>. It only works while <b>Active</b>.</p>
          {wf.status !== 'Active' ? <div className="wf-problems"><strong>This automation is a Draft</strong>Switch it to Active (top right) to accept requests. Test runs always work.</div> : null}
          <span className="wf-label">WEBHOOK URL</span>
          <div className="wf-field-row">
            <code>POST {url}</code>
            <button className="btn small" onClick={() => copy(url, 'URL')}><Icon name="copy" /> Copy</button>
          </div>
          <span className="wf-label">SECRET TOKEN (SENT AS THE X-WEBHOOK-TOKEN HEADER)</span>
          <div className="wf-field-row">
            <code>{reveal ? token : token.slice(0, 4) + '•'.repeat(18)}</code>
            <button className="btn small" onClick={() => setReveal((r) => !r)}><Icon name="eye" /> {reveal ? 'Hide' : 'Reveal'}</button>
            <button className="btn small" onClick={() => copy(token, 'Token')}><Icon name="copy" /> Copy</button>
            <button className="btn small danger" onClick={rotate}><Icon name="refresh" /> Rotate</button>
          </div>
          <span className="wf-label">EXAMPLE</span>
          <pre className="wf-code">{curl}</pre>
        </>
      ) : null}
    </section>
  )
}
