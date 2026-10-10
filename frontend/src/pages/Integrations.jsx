import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import { integrations } from '../data/integrations'

export default function Integrations() {
  const toast = useToast()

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
      <div className="integration-grid">
        {integrations.map((d) => {
          const connected = d[4].indexOf('Connected') >= 0 || d[4].indexOf('Test mode') >= 0
          return (
            <article className="card integration-card" key={d[0]}>
              <div className="integration-head">
                <span className={'integration-logo ' + d[2]}>
                  <Icon name={d[3]} size={21} />
                </span>
                {connected ? <Badge status={d[4].indexOf('Test mode') >= 0 ? 'Test mode' : 'Connected'} /> : null}
              </div>
              <h3>{d[0]}</h3>
              <p>{d[1]}</p>
              <div className="integration-foot">
                <span className="integration-note">{d[4]}</span>
                <button
                  className="btn small"
                  onClick={() =>
                    toast(
                      d[4].indexOf('Connected') >= 0 || d[4].indexOf('Test mode') >= 0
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
