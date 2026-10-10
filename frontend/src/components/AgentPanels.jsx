import { useNavigate } from 'react-router-dom'
import Badge from './ui/Badge'
import Icon from '../icons/Icon'
import { useApi } from '../hooks/useApi'

// Everything the assistant can do right now, grouped by module. Read from the backend, so it follows Settings and Integrations.
export function Capabilities() {
  const { data, error } = useApi('/api/ai/capabilities', { until: () => false, intervalMs: 10000 })
  const groups = {}
  for (const c of data?.capabilities ?? []) (groups[c.module] ??= []).push(c)

  return (
    <div className="ag-caps">
      <div className="section-heading">
        <div>
          <h2>What Nexus can do</h2>
          <p>It reads freely, acts within your limits, and asks a person before anything sensitive.</p>
        </div>
      </div>
      {error ? <div style={{ color: '#b42318', fontSize: 10 }}>Couldn’t load this: {error}</div> : null}
      {Object.entries(groups).map(([module, items]) => (
        <div className="ag-group" key={module}>
          <h3>{module.toUpperCase()}</h3>
          {items.map((c) => (
            <div className={'ag-cap' + (c.available ? '' : ' off')} key={c.tool}>
              <span className={'ag-kind ' + c.kind}>{c.kind === 'read' ? 'Reads' : 'Acts'}</span>
              <span className="ag-grow">
                {c.description}
                {c.approval ? (
                  <small>
                    <Icon name="shield" size={9} /> {c.approval}
                  </small>
                ) : null}
                {!c.available ? <small className="warn">{c.unavailableReason}</small> : null}
              </span>
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

// What the assistant has done lately; each row opens that run (plan, steps, audit trail).
export function RecentActions({ currentId }) {
  const navigate = useNavigate()
  const { data } = useApi('/api/tasks/?limit=8', { until: () => false, intervalMs: 5000 })
  const rows = data?.tasks ?? []
  return (
    <div className="ag-recent">
      <div className="section-heading">
        <div>
          <h2>Recent actions</h2>
          <p>Every request is a task with its own plan and audit trail</p>
        </div>
        <button className="link-btn" onClick={() => navigate('/tasks')}>
          All tasks <Icon name="arrow" size={10} />
        </button>
      </div>
      {rows.length === 0 ? <div style={{ color: '#9097a5', fontSize: 10 }}>Nothing yet. Ask Nexus something.</div> : null}
      {rows.map((t) => (
        <button key={t.id} className={'ag-run' + (t.id === currentId ? ' on' : '')} onClick={() => navigate('/command?task=' + t.id)}>
          <span className="ag-grow">
            <b>{t.name}</b>
            <small>
              {t.agent} · {t.started}
            </small>
          </span>
          <Badge status={t.status} />
        </button>
      ))}
    </div>
  )
}
