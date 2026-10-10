import { useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from './ui/Badge'
import { useToast } from '../context/toast'

const steps = [
  ['done', 'Checked CRM records', '9:42:06 AM'],
  ['done', 'Reviewed 12 leads', '9:42:08 AM'],
  ['done', 'Drafted 9 emails', '9:42:14 AM'],
  ['live', 'Requested human approval', 'Waiting'],
]

export default function TaskDrawer({ task, open, onClose }) {
  const navigate = useNavigate()
  const toast = useToast()

  if (!task) {
    return <aside id="drawer" className="task-drawer" aria-hidden="true" />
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
            <div className="eyebrow">TASK DETAILS · NXS-2048</div>
            <h2>{task.name}</h2>
            <p>Created by {task.by} · Today at 9:42 AM</p>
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
            <strong>Today, 9:43 AM</strong>
          </div>
        </div>
        <div className="drawer-section">
          <h3>Execution steps</h3>
          {steps.map((s) => (
            <div className="audit-event" key={s[1]}>
              <span className="event-marker">
                <Icon name={s[0] === 'done' ? 'check' : 'clock'} />
              </span>
              <div>
                <div className="event-title">{s[1]}</div>
                <div className="event-time">{s[2]}</div>
              </div>
            </div>
          ))}
        </div>
        <div className="drawer-section">
          <h3>Output preview</h3>
          <div className="output-box">
            9 personalized follow-up drafts are ready for review. 3 records were excluded based on the active conversation policy. Emails will not be sent until approved.
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, marginTop: 15 }}>
          <button className="btn" onClick={onClose}>
            Close
          </button>
          <button className="btn primary" onClick={() => navigate('/approvals')}>
            Review approval
          </button>
          <button className="btn" onClick={() => toast('Retry queued · Demo only')}>
            <Icon name="refresh" /> Retry
          </button>
        </div>
      </div>
    </aside>
  )
}
