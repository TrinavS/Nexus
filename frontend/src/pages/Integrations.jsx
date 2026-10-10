import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import LoadState from '../components/ui/LoadState'
import PageHeading from '../components/ui/PageHeading'
import { useApi } from '../hooks/useApi'

export default function Integrations() {
  const { data, loading, error } = useApi('/api/integrations')

  return (
    <>
      <PageHeading
        eyebrow="CONNECTED TOOLS"
        title="Integrations"
        desc="The tools your agents act through. Each connector below is built in and simulated, so agents can do realistic work without touching a real system."
      />
      <div className="demo-banner">
        <Icon name="plug" />
        These are demo connectors. They behave like the real tools, but nothing leaves this workspace: no email is sent and no money moves.
      </div>
      <LoadState loading={loading} error={error}>
        <div className="integration-grid">
          {data?.integrations.map((d) => (
            <article className="card integration-card" key={d.id}>
              <div className="integration-head">
                <span className={'integration-logo ' + d.brand}>
                  <Icon name={d.icon} size={21} />
                </span>
                {d.connected ? <Badge status={d.status.indexOf('Test mode') >= 0 ? 'Test mode' : 'Connected'} /> : null}
              </div>
              <h3>{d.name}</h3>
              <p>{d.desc}</p>
              <div className="integration-foot">
                <span className="integration-note">{d.status}</span>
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
          Agents only use the connectors listed under “Used by”. Anything that would change the outside world, such as sending an
          email or issuing a refund over $1,000, pauses on the Approvals page first, and every call is recorded in Activity Logs.
        </p>
      </div>
    </>
  )
}
