import { useNavigate } from 'react-router-dom'
import Badge from '../ui/Badge'
import Icon from '../../icons/Icon'

export default function RunsPanel({ runs, onTest }) {
  const navigate = useNavigate()
  return (
    <section className="card wf-panel">
      <h2>Run history</h2>
      <p>Every run is a task: open one to see each step, approve it if it paused, or follow it in the audit trail.</p>
      {runs.length === 0 ? (
        <div className="wf-empty">
          No runs yet.
          <br />
          <button className="btn small primary" style={{ marginTop: 10 }} onClick={onTest}>
            <Icon name="play" /> Run a test
          </button>
        </div>
      ) : (
        runs.map((r) => (
          <div className="wf-run" key={r.id}>
            <span className="wf-run-id">{r.id}</span>
            <span className="wf-run-name" title={r.name}>{r.name}</span>
            <Badge status={r.status} />
            <span className="wf-run-id">{r.started}</span>
            <span style={{ display: 'flex', gap: 10 }}>
              <button className="link-btn" onClick={() => navigate('/command?task=' + r.id)}>
                Open
              </button>
              <button className="link-btn" onClick={() => navigate('/activity?task=' + r.id)}>
                Audit
              </button>
            </span>
          </div>
        ))
      )}
    </section>
  )
}
