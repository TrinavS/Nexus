import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { RUN_STATUS, fmtDuration } from './flowTree'

const TONE = { completed: 'complete', failed: 'failed', cancelled: 'rejected', rejected: 'rejected', waiting: 'pending', running: 'progress', queued: 'progress' }
const WAIT = { delay: 'for a delay to end', retry: 'to retry a failed step', approval: 'for a manager’s approval' }
const STEP_TONE = { done: 'done', failed: 'failed', waiting: 'live', retrying: 'failed', skipped: 'skipped' }
const STEP_WORD = { done: 'Done', failed: 'Failed', waiting: 'Waiting', retrying: 'Retried', skipped: 'Skipped' }
const refresh = () => window.dispatchEvent(new Event('nexus:changed'))

export function RunBadge({ run }) {
  return <span className={'status ' + (TONE[run.status] || 'idle')}>{RUN_STATUS[run.status] || run.status}</span>
}

export function RunDrawer({ runId, onClose }) {
  const toast = useToast()
  const navigate = useNavigate()
  const { data: run, error } = useApi('/api/workflows/runs/' + runId, { until: (r) => ['completed', 'failed', 'cancelled', 'rejected'].includes(r.status), intervalMs: 1500 })

  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])

  async function act(path, ok) {
    try {
      await api(`/api/workflows/runs/${runId}/${path}`, { method: 'POST' })
      toast(ok)
      refresh()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <div className="crm-backdrop" onClick={onClose} />
      <aside className="crm-panel au-drawer" role="dialog" aria-modal="true" aria-label="Run details">
        {error ? <div style={{ padding: 24, color: '#b42318' }}>Couldn’t load this run: {error}</div> : null}
        {!run && !error ? <div style={{ padding: 24, color: '#9097a5' }}>Loading…</div> : null}
        {run ? (
          <>
            <div className="crm-panel-head">
              <div className="au-grow">
                <h2>
                  Run #{run.id} · {run.workflowName}
                </h2>
                <div className="crm-sub" style={{ marginTop: 5 }}>
                  <RunBadge run={run} /> &nbsp; {run.triggerLabel || run.trigger} · started {run.started}
                  {run.durationSec != null ? ` · took ${fmtDuration(run.durationSec)}` : ''}
                </div>
              </div>
              <button className="icon-btn" onClick={onClose} aria-label="Close">
                <Icon name="close" />
              </button>
            </div>
            <div className="crm-panel-body">
              {run.status === 'waiting' ? (
                <div className="au-note">
                  Waiting {WAIT[run.waitingFor]}
                  {run.resumeAt ? `. Continues ${run.resumeAt}` : ''}.
                  {run.approvalId ? (
                    <button className="link-btn" onClick={() => navigate('/approvals')}>
                      Open Approvals
                    </button>
                  ) : null}
                </div>
              ) : null}
              {run.error ? <div className="au-note bad">{run.error}</div> : null}
              <div className="au-actions">
                {['queued', 'waiting'].includes(run.status) ? (
                  <button className="btn small danger" onClick={() => window.confirm('Cancel this run? Anything waiting for approval is withdrawn.') && act('cancel', 'Run cancelled.')}>
                    <Icon name="close" /> Cancel run
                  </button>
                ) : null}
                {run.status === 'failed' ? (
                  <button className="btn small primary" onClick={() => act('retry', 'Retrying from the failed step.')}>
                    <Icon name="refresh" /> Retry from the failed step
                  </button>
                ) : null}
              </div>
              <section>
                <h3>EXECUTION LOG</h3>
                {run.steps.length === 0 ? <div className="crm-sub">Nothing has run yet.</div> : null}
                <div className="timeline">
                  {run.steps.map((s, i) => (
                    <div className={'timeline-step ' + STEP_TONE[s.state]} key={i}>
                      <div className="step-dot">{s.state === 'done' ? <Icon name="check" size={9} /> : null}</div>
                      <div className="step-text">
                        <div className="step-name">
                          {s.name} {s.attempt > 1 ? <span className="au-attempt">attempt {s.attempt}</span> : null}
                        </div>
                        <div className="step-detail">{s.detail}</div>
                      </div>
                      <span className="step-time">{STEP_WORD[s.state]}</span>
                    </div>
                  ))}
                </div>
              </section>
              <section>
                <h3>TRIGGER DATA</h3>
                <pre className="wf-code">{Object.keys(run.payload).length ? JSON.stringify(run.payload, null, 2) : '(none)'}</pre>
              </section>
              {Object.keys(run.outputs).length ? (
                <section>
                  <h3>WHAT EACH STEP PRODUCED</h3>
                  <pre className="wf-code">{JSON.stringify(run.outputs, null, 2)}</pre>
                </section>
              ) : null}
            </div>
          </>
        ) : null}
      </aside>
    </>
  )
}

export function RunRows({ runs, onOpen, showWorkflow }) {
  return runs.map((r) => (
    <button className="au-run" key={r.id} onClick={() => onOpen(r.id)}>
      <span className="au-run-id">#{r.id}</span>
      <span className="au-grow">
        <b>{showWorkflow ? r.workflowName : r.triggerLabel || r.trigger}</b>
        <small>
          {showWorkflow ? `${r.triggerLabel || r.trigger} · ` : ''}
          {r.startedAgo}
          {r.durationSec != null ? ` · ${fmtDuration(r.durationSec)}` : ''}
          {r.status === 'waiting' ? ` · waiting ${WAIT[r.waitingFor]}` : ''}
        </small>
        {r.status === 'failed' && r.error ? <small className="au-err">{r.error}</small> : null}
      </span>
      <RunBadge run={r} />
    </button>
  ))
}
