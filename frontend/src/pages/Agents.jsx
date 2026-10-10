import Icon from '../icons/Icon'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import AgentCard from '../components/AgentCard'
import { useToast } from '../context/toast'
import { agents } from '../data/agents'

export default function Agents() {
  const toast = useToast()

  return (
    <>
      <PageHeading
        eyebrow="YOUR AUTOMATION TEAM"
        title="AI Agents"
        desc="Purpose-built agents that handle routine work with clear permissions and human oversight."
      >
        <button className="btn primary" onClick={() => toast('Agent builder opened · Demo only')}>
          <Icon name="plus" /> Create new agent
        </button>
      </PageHeading>
      <DemoBanner />
      <div className="agent-grid">
        {agents.map((a) => (
          <AgentCard key={a.name} agent={a} />
        ))}
      </div>
      <div className="card info-panel" style={{ marginTop: 14 }}>
        <h3>Designed for people to stay in control</h3>
        <p>
          Agents show their plan, use only configured tools, and request approval for sensitive actions. This prototype uses
          illustrative, non-connected data.
        </p>
      </div>
    </>
  )
}
