import { useNavigate } from 'react-router-dom'
import Badge from '../ui/Badge'
import Icon from '../../icons/Icon'
import { Bar, Ring } from '../ui/viz'

const count = (runs, word) => runs.filter((r) => r.status.toLowerCase().includes(word)).length

// Health of one workflow, counted from its own runs: nothing here is estimated.
export function RunStats({ runs }) {
  const done = count(runs, 'complete')
  const failed = count(runs, 'fail')
  const waiting = runs.filter((r) => /await|pending/i.test(r.status)).length
  const finished = done + failed
  const rate = finished ? Math.round((done / finished) * 100) : null
  return (
    <section className="card pad wf-stats" aria-label="Workflow health">
      <Ring value={rate} label="success" size={92} stroke={8} />
      <dl>
        <div>
          <dt>Runs</dt>
          <dd>{runs.length}</dd>
        </div>
        <div>
          <dt>Completed</dt>
          <dd>{done}</dd>
        </div>
        <div>
          <dt>Awaiting approval</dt>
          <dd className={waiting ? 'warn' : ''}>{waiting}</dd>
        </div>
        <div>
          <dt>Failed</dt>
          <dd className={failed ? 'bad' : ''}>{failed}</dd>
        </div>
      </dl>
      {runs.length ? (
        <div className="wf-last">
          <span>Last run</span>
          <b>{runs[0].started}</b>
          <Badge status={runs[0].status} />
        </div>
      ) : (
        <div className="wf-last">
          <span>No runs yet</span>
          <b>Try a test run to see how it behaves.</b>
        </div>
      )}
    </section>
  )
}

// Execution history as a table. `limit` shows the latest few when it is embedded under the canvas.
export default function RunsPanel({ runs, onTest, limit, onMore }) {
  const navigate = useNavigate()
  const rows = limit ? runs.slice(0, limit) : runs
  return (
    <section className="card pad wf-panel">
      <div className="section-heading">
        <div>
          <h2>Execution history</h2>
          <p>Every run is a task: open one to see each step, approve it if it paused, or follow it in the audit trail.</p>
        </div>
        {limit && runs.length > limit ? (
          <button className="link-btn" onClick={onMore}>
            View all {runs.length} <Icon name="arrow" size={12} />
          </button>
        ) : null}
      </div>
      {runs.length === 0 ? (
        <div className="wf-empty">
          No runs yet.
          <br />
          <button className="btn small primary" style={{ marginTop: 10 }} onClick={onTest}>
            <Icon name="play" /> Run a test
          </button>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="data-table runs-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Status</th>
                <th>Run</th>
                <th>Started</th>
                <th>Progress</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} onClick={() => navigate('/command?task=' + r.id)}>
                  <td className="mono">{r.id}</td>
                  <td>
                    <Badge status={r.status} />
                  </td>
                  <td className="strong" title={r.name}>{r.name}</td>
                  <td>{r.started}</td>
                  <td className="prog">
                    <Bar value={r.progress ?? 0} tone={/fail/i.test(r.status) ? 'red' : /complete/i.test(r.status) ? 'green' : 'violet'} />
                  </td>
                  <td className="act">
                    <button
                      className="link-btn"
                      onClick={(e) => {
                        e.stopPropagation()
                        navigate('/activity?task=' + r.id)
                      }}
                    >
                      Audit
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
