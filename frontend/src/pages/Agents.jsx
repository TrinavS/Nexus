import Icon from '../icons/Icon'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import AgentCard from '../components/AgentCard'
import { useNavigate } from 'react-router-dom'
import LoadState from '../components/ui/LoadState'
import { useApi } from '../hooks/useApi'

export default function Agents() {
  const navigate = useNavigate()
  const { data, loading, error } = useApi('/api/agents')

  return (
    <>
      <PageHeading
        eyebrow="YOUR AUTOMATION TEAM"
        title="AI Agents"
        desc="Purpose-built agents that handle routine work with clear permissions and human oversight."
      >
        <button className="btn primary" onClick={() => navigate('/settings?section=agents')}>
          <Icon name="shield" /> What agents can do
        </button>
      </PageHeading>
      <DemoBanner />
      <LoadState loading={loading} error={error}>
        <div className="agent-grid">
          {data?.agents.map((a) => (
            <AgentCard key={a.id} agent={a} />
          ))}
        </div>
      </LoadState>
      <div className="card info-panel" style={{ marginTop: 14 }}>
        <h3>Designed for people to stay in control</h3>
        <p>
          Agents show their plan, use only the connectors listed on the Integrations page, and request approval for sensitive actions. Their numbers come from the tasks they have actually run.</p>
      </div>
    </>
  )
}
