import { useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from './ui/Badge'
import { useApi } from '../hooks/useApi'
import { useStartTask } from '../hooks/useStartTask'

export default function TaskDrawer({ task: ref, open, onClose }) {
  const navigate = useNavigate()
  const startTask = useStartTask()
  const { data: task, error } = useApi(ref ? `/api/tasks/${ref.id}` : null)

  if (!ref) {
    return <aside id="drawer" className="task-drawer" aria-hidden="true" />
  }

  if (!task) {
    return (
      <aside
        id="drawer"
        className={'task-drawer ' + (open ? 'open' : '')}
        onClick={(e) => e.target === e.currentTarget && onClose()}
      >
        <div className="drawer-panel" style={{ padding: 24, color: '#9097a5' }}>
          {error ? 'Couldn’t load task: ' + error : 'Loading…'}
        </div>
      </aside>
    )
  }

  return (
    <aside
      id="drawer"
      className={'task-drawer ' + (open ? 'open' : '')}
      aria-hidden={!open}
      onClick={(e) => {
        if (e.target.classList.contains('task-drawer')) onClose()
      }}
    >
      <div className="drawer-panel">
        <div className="drawer-top">
          <div>
            <div className="eyebrow">TASK DETAILS · {task.id}</div>
            <h2>{task.name}</h2>
            <p>Created by {task.by} · {task.started}</p>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <Icon name="close" />
          </button>
        </div>
        <div className="drawer-section">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <h3>Execution status</h3>
            <Badge status={task.status} />
          </div>
          <div className="drawer-progress">
            <span></span>
          </div>
          <div className="detail-row">
            <span>Agent</span>
            <strong>{task.agent}</strong>
          </div>
          <div className="detail-row">
            <span>Started</span>
            <strong>{task.started}</strong>
          </div>
          <div className="detail-row">
            <span>Updated</span>
            <strong>{task.updated}</strong>
          </div>
        </div>
        <div className="drawer-section">
          <h3>Execution steps</h3>
          {task.steps.length === 0 && <div className="event-time">No steps recorded yet.</div>}
          {task.steps.map((s) => (
            <div className="audit-event" key={s.name}>
              <span className="event-marker">
                <Icon name={s.state === 'done' ? 'check' : 'clock'} />
              </span>
              <div>
                <div className="event-title">{s.name}</div>
                <div className="event-time">{s.time}</div>
              </div>
            </div>
          ))}
        </div>
        {task.output ? (
          <div className="drawer-section">
            <h3>Output preview</h3>
            <div className="output-box" style={{ whiteSpace: 'pre-line' }}>
              {task.output}
            </div>
          </div>
        ) : null}
        <div style={{ display: 'flex', gap: 8, marginTop: 15 }}>
          <button className="btn" onClick={onClose}>
            Close
          </button>
          {task.status === 'Awaiting approval' ? (
            <button className="btn primary" onClick={() => navigate('/approvals')}>
              Review approval
            </button>
          ) : null}
          <button className="btn" onClick={() => navigate('/command?task=' + task.id)}>
            Open in Command Center
          </button>
          <button className="btn" onClick={() => navigate('/activity?task=' + task.id)}>
            Audit trail
          </button>
          {['Failed', 'Rejected'].includes(task.status) && !task.workflowId ? (
            <button
              className="btn"
              onClick={async () => {
                if (await startTask(task.request)) onClose()
              }}
            >
              <Icon name="refresh" /> Retry
            </button>
          ) : null}
        </div>
      </div>
    </aside>
  )
}
