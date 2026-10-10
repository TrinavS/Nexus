import Icon from '../icons/Icon'
import Badge from './ui/Badge'
import { useToast } from '../context/toast'

export default function AgentCard({ agent }) {
  const toast = useToast()

  return (
    <article className="card agent-card">
      <div className="agent-card-head">
        <span className={'agent-icon ' + agent.color}>
          <Icon name={agent.icon} />
        </span>
        <Badge status={agent.status} />
      </div>
      <h3>{agent.name}</h3>
      <p>{agent.type}. Runs with clear guardrails and step-by-step audit trails.</p>
      <div className="agent-stats">
        <div>
          <strong>{agent.tasks.toLocaleString()}</strong>
          <span>Tasks completed</span>
        </div>
        <div>
          <strong>98.4%</strong>
          <span>Success rate</span>
        </div>
        <div>
          <strong>{agent.last}</strong>
          <span>Last run</span>
        </div>
      </div>
      <div className="agent-footer">
        <span className="agent-last">Updated just now</span>
        <button className="btn small" onClick={() => toast(agent.name + ' details · Demo only')}>
          Open agent <Icon name="arrow" size={11} />
        </button>
      </div>
    </article>
  )
}
