import Icon from '../icons/Icon'
import Badge from './ui/Badge'
import { useNavigate } from 'react-router-dom'

export default function AgentCard({ agent }) {
  const navigate = useNavigate()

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
          <strong>{agent.successRate == null ? '—' : agent.successRate + '%'}</strong>
          <span>Success rate</span>
        </div>
        <div>
          <strong>{agent.last}</strong>
          <span>Last run</span>
        </div>
      </div>
      <div className="agent-footer">
        <span className="agent-last">{agent.status === 'Active' ? 'Has work in progress' : 'Free for new tasks'}</span>
        <button className="btn small" onClick={() => navigate('/tasks?q=' + encodeURIComponent(agent.name))}>
          View its tasks <Icon name="arrow" size={11} />
        </button>
      </div>
    </article>
  )
}
