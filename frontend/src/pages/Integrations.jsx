import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import LoadState from '../components/ui/LoadState'
import { useApi } from '../hooks/useApi'

export default function Integrations() {
  const toast = useToast()
  const { data, loading, error } = useApi('/api/integrations')

  return (
    <>
      <PageHeading
        eyebrow="CONNECTED TOOLS"
        title="Integrations"
        desc="Connect the tools your agents can use. Permissions are scoped and visible for each integration."
      >
        <button className="btn" onClick={() => toast('Integration directory refreshed.')}>
          <Icon name="refresh" /> Refresh
        </button>
      </PageHeading>
      <div className="demo-banner">
        <Icon name="plug" />
        All connection labels are illustrative demo states. No external service is connected from this prototype.
      </div>
      <LoadState loading={loading} error={error}>
      <div className="integration-grid">
        {data?.integrations.map((d) => {
          const connected = d.connected
          return (
            <article className="card integration-card" key={d.id}>
              <div className="integration-head">
                <span className={'integration-logo ' + d.brand}>
                  <Icon name={d.icon} size={21} />
                </span>
                {connected ? <Badge status={d.status.indexOf('Test mode') >= 0 ? 'Test mode' : 'Connected'} /> : null}
              </div>
              <h3>{d.name}</h3>
              <p>{d.desc}</p>
              <div className="integration-foot">
                <span className="integration-note">{d.status}</span>
                <button
                  className="btn small"
                  onClick={() =>
                    toast(
                      connected
                        ? 'Integration settings · Demo only'
                        : 'Connect flow opened · Demo only',
                    )
                  }
                >
                  {connected ? 'Configure' : 'Connect'}
                </button>
              </div>
            </article>
          )
        })}
      </div>
      </LoadState>
      <div className="card info-panel" style={{ marginTop: 14 }}>
        <h3>Scoped access by design</h3>
        <p>
          Choose which agents can use each integration, review requested scopes, and revoke access at any time. Stripe is shown
          in test mode for this demo.
        </p>
      </div>
    </>
  )
}
