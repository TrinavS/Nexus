import { api } from '../api'
import Icon from '../icons/Icon'
import { useToast } from '../context/toast'
import Badge from '../components/ui/Badge'
import LoadState from '../components/ui/LoadState'
import PageHeading from '../components/ui/PageHeading'
import { useApi } from '../hooks/useApi'

export default function Integrations() {
  const toast = useToast()
  const { data, loading, error } = useApi('/api/integrations')
  const { data: inboxMeta } = useApi('/api/inbox/summary')

  async function flip(d) {
    try {
      await api('/api/integrations/' + d.id, { method: 'PUT', body: JSON.stringify({ connected: !d.connected }) })
      window.dispatchEvent(new Event('nexus:changed'))
      toast(d.connected ? `${d.name} switched off. Agents that rely on it will stop and say why.` : `${d.name} switched on.`)
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="CONNECTED TOOLS"
        title="Integrations"
        desc="The tools your agents act through. Each connector below is built in and simulated, so agents can do realistic work without touching a real system."
      />
      <div className="demo-banner">
        <Icon name="plug" />
        Most connectors are demos. Inbox email replies use SMTP when configured; marketing email and other connector actions remain simulated.
      </div>
      <LoadState loading={loading} error={error}>
        <div className="integration-grid">
          {data?.integrations.map((d) => (
            <article className="card integration-card" key={d.id}>
              <div className="integration-head">
                <span className={'integration-logo ' + d.brand}>
                  <Icon name={d.icon} size={21} />
                </span>
                {d.connected ? <Badge status={d.status.indexOf('Test mode') >= 0 ? 'Test mode' : 'Connected'} /> : d.available ? <Badge status="Switched off" /> : null}
              </div>
              <h3>{d.name}</h3>
              <p>{d.desc}</p>
              <div className="integration-foot">
                <span className="integration-note">
                  {d.name === 'Email'
                    ? inboxMeta?.emailTransport?.configured
                      ? `Inbox SMTP ready · ${inboxMeta.emailTransport.host}:${inboxMeta.emailTransport.port}`
                      : inboxMeta?.emailTransport?.smtpConfigured && !inboxMeta?.emailTransport?.channelEnabled
                        ? 'Email connector switched off · inbox replies are disabled'
                        : 'Inbox SMTP not configured · email replies cannot be sent'
                    : d.status}
                </span>
                <button className="btn small" disabled={!d.available} onClick={() => flip(d)} aria-label={`${d.connected ? 'Switch off' : 'Switch on'} ${d.name}`}>
                  {!d.available ? 'Coming soon' : d.connected ? 'Switch off' : 'Switch on'}
                </button>
              </div>
              <div className="card-sub" style={{ marginTop: 8 }}>
                {d.usedBy ? `Used by: ${d.usedBy}` : 'Not used by any agent yet'}
              </div>
            </article>
          ))}
        </div>
      </LoadState>
      <div className="card info-panel" style={{ marginTop: 14 }}>
        <h3>How connectors fit in</h3>
        <p>
          Agents only use the connectors listed under “Used by”. Agent actions that need review pause on the Approvals page, and activity is recorded in Activity Logs. Inbox replies are sent by a person; email replies use configured SMTP. Switch a connector off and the agents that rely on it stop and say why.
        </p>
      </div>
    </>
  )
}
