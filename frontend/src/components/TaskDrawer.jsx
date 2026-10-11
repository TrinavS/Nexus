import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from './ui/Badge'
import { useApi } from '../hooks/useApi'
import { useStartTask } from '../hooks/useStartTask'
import { api } from '../api'
import { useToast } from '../context/toast'
import EvidenceList from './ui/EvidenceList'

const SETTLED = ['Completed', 'Failed', 'Awaiting approval', 'Awaiting input', 'Awaiting review', 'Rejected']

export default function TaskDrawer({ task: ref, open, onClose }) {
  const navigate = useNavigate()
  const startTask = useStartTask()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const { data: task, error } = useApi(ref ? `/api/tasks/${ref.id}` : null, { until: (value) => SETTLED.includes(value.status), intervalMs: 1200 })

  async function retry() {
    setBusy(true)
    try {
      await api(`/api/tasks/${task.id}/retry`, { method: 'POST', body: JSON.stringify({}) })
      window.dispatchEvent(new Event('nexus:changed'))
      toast('Retrying from the failed step · earlier completed steps were kept')
    } catch (e) { toast(e.message) } finally { setBusy(false) }
  }

  async function rollback() {
    const names = task.rollbackOptions.map((item) => item.title).join(', ')
    if (!window.confirm(`Delete only these unchanged, unpublished drafts created by this task?\n\n${names}`)) return
    setBusy(true)
    try {
      await api(`/api/tasks/${task.id}/rollback`, { method: 'POST', body: JSON.stringify({}) })
      window.dispatchEvent(new Event('nexus:changed'))
      toast('Safe rollback completed · unpublished drafts removed')
    } catch (e) { toast(e.message) } finally { setBusy(false) }
  }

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
            <span style={{ width: `${task.progress?.percent ?? 0}%` }}></span>
          </div>
          <div className="detail-row"><span>Steps complete</span><strong>{task.progress?.done ?? 0} of {task.progress?.total ?? task.steps.length}</strong></div>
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
            <div className={'audit-event execution-trace ' + s.state} key={s.id}>
              <span className={'event-marker trace-marker ' + s.state}>
                <Icon name={s.state === 'done' ? 'check' : s.state === 'failed' ? 'close' : s.state === 'unverified' ? 'shield' : s.state === 'live' ? 'bolt' : 'clock'} />
              </span>
              <div>
                <div className="event-title">{s.name}{s.attempt > 1 ? <span className="trace-attempt">Attempt {s.attempt}</span> : null}</div>
                {s.detail ? <div className="trace-detail">{s.detail}</div> : null}
                <EvidenceList items={s.evidence} />
                <div className="event-time">{s.state === 'live' ? `Running since ${s.startedAt || s.time}` : s.state === 'pending' ? 'Queued' : s.state === 'skipped' ? 'Skipped' : s.state === 'unverified' ? 'Needs verification' : s.finishedAt || s.time}</div>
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
        {task.messages.filter((m) => m.evidence?.length).length ? <div className="drawer-section"><h3>Evidence used</h3>{task.messages.filter((m) => m.evidence?.length).map((m, i) => <EvidenceList key={i} items={m.evidence} />)}</div> : null}
        {task.status === 'Failed' || task.retryAvailable ? <div className="trace-recovery"><strong>Recovery</strong><p>{task.retryAvailable ? 'This incomplete step can be reconciled or safely retried. Earlier completed steps will not run again.' : 'This step may have changed business data. Review its saved-record status before starting another task.'}</p></div> : null}
        <div className="drawer-task-actions">
          <button className="btn" onClick={onClose}>
            Close
          </button>
          {task.status === 'Awaiting approval' ? (
            <button className="btn primary" onClick={() => navigate('/approvals')}>
              Review approval
            </button>
          ) : null}
          {task.status === 'Awaiting input' ? <button className="btn primary" onClick={() => navigate('/command?task=' + task.id)}>Provide clarification</button> : null}
          <button className="btn" onClick={() => navigate('/command?task=' + task.id)}>
            Open in Command Center
          </button>
          <button className="btn" onClick={() => navigate('/activity?task=' + task.id)}>
            Audit trail
          </button>
          {task.retryAvailable ? <button className="btn primary" disabled={busy} onClick={retry}><Icon name="refresh" />{busy ? 'Recovering…' : 'Recover incomplete step'}</button> : null}
          {['Failed', 'Rejected'].includes(task.status) && !task.workflowId && !task.retryAvailable ? <button className="btn" onClick={async () => { if (await startTask(task.request)) onClose() }}><Icon name="refresh" /> Start a new task</button> : null}
          {task.rollbackOptions?.length ? <button className="btn danger" disabled={busy} onClick={rollback}><Icon name="undo" /> Roll back safe drafts</button> : null}
        </div>
      </div>
    </aside>
  )
}
