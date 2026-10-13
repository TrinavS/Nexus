import { useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import { Capabilities, RecentActions } from '../components/AgentPanels'
import PlanReview from '../components/control/PlanReview'
import { PlanResults, TraceDrawer } from '../components/control/PlanResults'
import PageHeading from '../components/ui/PageHeading'
import { useApi } from '../hooks/useApi'
import { useMe } from '../hooks/useMe'
import { useStartTask } from '../hooks/useStartTask'
import { api } from '../api'
import { useToast } from '../context/toast'
import Rich from '../utils/rich'
import EvidenceList from '../components/ui/EvidenceList'

// The task is done changing by itself once it finishes or waits for a person.
const SETTLED = ['Completed', 'Failed', 'Awaiting approval', 'Awaiting input', 'Awaiting review', 'Rejected']
const agentIcons = {
  'Sales Agent': 'users',
  'Finance Agent': 'rupee',
  'Procurement Agent': 'file',
  'Scheduling Agent': 'calendar',
}

// Starter requests, grouped by what Nexus does with them, so the first screen explains the three kinds of work.
const starters = [
  {
    title: 'Ask about your business',
    blurb: 'Answers come straight from your records.',
    icon: 'search',
    items: ['How many contacts are in Negotiation?', 'What is our billing usage this period?', 'Are there any urgent conversations in the inbox?'],
  },
  {
    title: 'Get something done',
    blurb: 'Nexus acts within your limits and asks first when it matters.',
    icon: 'bolt',
    items: ['Add a contact Jane Doe from Acme Corp jane@acme.example', 'Create an invoice for Northstar Studio for ₹750', 'Refund invoice INV-2084'],
  },
  {
    title: 'Plan and follow up',
    blurb: 'Multi-step work across modules, reviewed before it runs.',
    icon: 'workflow',
    items: ['Check the contacts in Proposal sent and draft a campaign for them', 'Plan a webinar about our reporting dashboard', 'Follow up with last week’s leads'],
  },
]

function Message({ user, children, time, initials }) {
  return (
    <div className={'message ' + (user ? 'user' : '')}>
      <div className="message-avatar">{user ? initials : <Icon name="spark" size={14} />}</div>
      <div>
        <div className="bubble">
          {children}
          <div className="bubble-meta">
            {user ? 'You' : 'Nexus'} · {time}
          </div>
        </div>
      </div>
    </div>
  )
}

function Timeline({ steps, awaiting }) {
  return (
    <div className="timeline">
      {steps.map((s, i) => {
        const cls = s.state === 'done' ? 'done' : s.state === 'live' ? 'live' : s.state
        return (
          <div className={'timeline-step ' + cls} key={s.id ?? i}>
            <div className="step-dot">{s.state === 'done' ? <Icon name="check" size={9} /> : s.state === 'unverified' ? <Icon name="shield" size={9} /> : null}</div>
            <div className="step-text">
              <div className="step-name">{s.name}{s.attempt > 1 ? <span className="trace-attempt">Attempt {s.attempt}</span> : null}</div>
              <div className="step-detail">{s.detail}</div>
              <EvidenceList items={s.evidence} />
              {awaiting && s.state === 'live' ? <div className="step-state">Needs your review</div> : null}
            </div>
            <span className="step-time">{s.state === 'skipped' ? 'Skipped' : s.state === 'failed' ? 'Failed' : s.state === 'unverified' ? 'Needs verification' : s.time}</span>
          </div>
        )
      })}
    </div>
  )
}

export default function CommandCenter() {
  const navigate = useNavigate()
  const startTask = useStartTask()
  const toast = useToast()
  const me = useMe()
  const [params] = useSearchParams()
  const taskId = params.get('task')
  // Text just sent, shown at once while the task is being created and loaded.
  const pending = useLocation().state?.pending || null
  const { data: task, error } = useApi(taskId ? '/api/tasks/' + taskId : null, { until: (t) => SETTLED.includes(t.status) })
  const [followUp, setFollowUp] = useState('')
  const [trace, setTrace] = useState(false)
  const [recoveryBusy, setRecoveryBusy] = useState(false)

  async function send() {
    if (!followUp.trim()) return
    if (task?.status === 'Awaiting input') {
      try {
        await api(`/api/tasks/${task.id}/reply`, { method: 'POST', body: JSON.stringify({ text: followUp.trim() }) })
        setFollowUp('')
        window.dispatchEvent(new Event('nexus:changed'))
      } catch (e) { toast(e.message) }
      return
    }
    const text = followUp
    setFollowUp('')
    if (!(await startTask(text))) setFollowUp(text)
  }

  async function retryFailedStep() {
    setRecoveryBusy(true)
    try {
      await api(`/api/tasks/${task.id}/retry`, { method: 'POST', body: JSON.stringify({}) })
      window.dispatchEvent(new Event('nexus:changed'))
      toast('Retrying from the failed step · completed steps were kept')
    } catch (e) { toast(e.message) } finally { setRecoveryBusy(false) }
  }

  async function rollbackSafeDrafts() {
    const titles = (task?.rollbackOptions ?? []).map((item) => item.title).join(', ')
    if (!window.confirm(`Delete only these unchanged, unpublished drafts created by this task?\n\n${titles}`)) return
    setRecoveryBusy(true)
    try {
      await api(`/api/tasks/${task.id}/rollback`, { method: 'POST', body: JSON.stringify({}) })
      window.dispatchEvent(new Event('nexus:changed'))
      toast('Safe rollback completed · unpublished drafts removed')
    } catch (e) { toast(e.message) } finally { setRecoveryBusy(false) }
  }

  const running = task && !SETTLED.includes(task.status)
  const doneSteps = task?.progress?.done ?? 0
  const awaiting = task?.status === 'Awaiting approval'

  return (
    <>
      <PageHeading
        eyebrow="NEXUS COMMAND CENTER"
        title="Your AI business agent"
        desc="Ask about your CRM, billing, marketing, webinars and inbox, or tell Nexus what to do. It plans the steps, runs them across modules, and pauses when your approval is needed."
      >
        <button className="btn" onClick={() => navigate('/tasks')}>
          <Icon name="clock" /> History
        </button>
        <button className="btn primary" onClick={() => navigate('/command')}>
          + New task
        </button>
      </PageHeading>

      <div className="layout-two">
        <section className="card chat-card">
          <div className="chat-header">
            <div className="chat-header-main">
              <span className="agent-icon">
                <Icon name="spark" />
              </span>
              <div>
                <h2>{task ? task.name : pending ? pending : 'New conversation'}</h2>
                <p>{task ? task.agent + ' · email and payments are simulated' : pending ? 'Starting…' : 'Describe a task to get started'}</p>
              </div>
            </div>
            {task ? <Badge status={task.status} /> : null}
          </div>
          <div className="chat-body">
            {error ? <div style={{ color: '#b42318', fontSize: 11 }}>Couldn’t load this task: {error}</div> : null}
            {!taskId && !pending ? (
              <div className="starters">
                <h3>What should we work on?</h3>
                <p>Describe it in your own words. Nexus plans the steps, runs them across modules, and pauses for you when something needs approval.</p>
                <div className="starter-groups">
                  {starters.map((g) => (
                    <div className="starter-group" key={g.title}>
                      <div className="starter-head">
                        <span className="agent-icon">
                          <Icon name={g.icon} />
                        </span>
                        <div>
                          <b>{g.title}</b>
                          <small>{g.blurb}</small>
                        </div>
                      </div>
                      {g.items.map((x) => (
                        <button key={x} className="starter" onClick={() => startTask(x)}>
                          {x}
                          <Icon name="arrow" size={13} />
                        </button>
                      ))}
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
            {task?.messages.map((m, i) => (
              <Message key={i} user={m.role === 'user'} time={m.time} initials={me.initials}>
                <><Rich text={m.content} /><EvidenceList items={m.evidence} /></>
              </Message>
            ))}
            {pending && !task ? (
              <>
                <Message user time="now" initials={me.initials}>
                  {pending}
                </Message>
                <div className="working"><i /><i /><i /> Nexus is getting started…</div>
              </>
            ) : null}
            {taskId && !task && !error && !pending ? <div style={{ color: '#9097a5', fontSize: 11 }}>Loading…</div> : null}
            {running ? <div className="working"><i /><i /><i /> Nexus is working…</div> : null}
          </div>
          <div className="chat-composer">
            <div className="composer-box">
              <textarea
                id="chat-command"
                value={followUp}
                onChange={(e) => setFollowUp(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    send()
                  }
                }}
                placeholder={task?.status === 'Awaiting input' ? 'Answer Nexus’s clarification…' : task ? 'Give Nexus another task…' : 'Describe the task you want done…'}
              />
              <div className="composer-bottom">
                <span>Enter to send · Shift + Enter for a new line</span>
                <button className="btn primary small" onClick={send}>
                  <Icon name="send" />
                </button>
              </div>
            </div>
          </div>
        </section>

        <section className="card execution-card">
          {task ? (
            <>
              <div className="execution-head">
                <div className="execution-agent">
                  <span className="agent-icon">
                    <Icon name={agentIcons[task.agent] || 'spark'} />
                  </span>
                  <div>
                    <div className="execution-agent-name">{task.agent}</div>
                    <div className="execution-agent-meta">
                      Task {task.id} · {running ? 'Running now' : task.status}
                    </div>
                  </div>
                </div>
              </div>
              <div className="task-current">
                <div className="task-current-label">Current task</div>
                <div className="task-current-title">{task.name}</div>
                <div className="task-current-time">
                  <Icon name="clock" size={10} /> &nbsp; Started {task.started}
                </div>
              </div>
              {task.plan && ['Awaiting review', 'Awaiting approval'].includes(task.status) ? <PlanReview key={task.plan.hash} task={task} /> : null}
              <div className="section-heading">
                <div>
                  <h2>Execution timeline</h2>
                  <p>Each step is visible and auditable</p>
                </div>
                <span style={{ fontSize: 8, color: '#777f8e' }}>
                  {doneSteps} of {task.progress?.total ?? task.steps.length} steps
                </span>
              </div>
              {task.steps.length === 0 ? <div style={{ color: '#9097a5', fontSize: 10 }}>Planning…</div> : <Timeline steps={task.steps} awaiting={awaiting} />}
              {task.plan ? <PlanResults plan={task.plan} onTrace={() => setTrace(true)} /> : null}
              {awaiting ? (
                <div className="summary-box">
                  <strong>
                    <Icon name="shield" size={12} /> &nbsp; Approval required before proceeding
                  </strong>
                  <p>A sensitive step is paused. Nothing will run until a manager reviews and approves it.</p>
                  <button className="btn success small" style={{ marginTop: 9 }} onClick={() => navigate('/approvals')}>
                    Review pending approval <Icon name="arrow" size={11} />
                  </button>
                </div>
              ) : null}
              {task.status === 'Awaiting input' ? <div className="summary-box"><strong>Clarification needed</strong><p>Answer in the composer to continue this same task. No business changes have been made yet.</p></div> : null}
              <div style={{ display: 'flex', gap: 14, marginTop: 12 }}>
                <button className="link-btn" style={{ paddingLeft: 0 }} onClick={() => navigate('/activity?task=' + task.id)}>
                  View audit trail <Icon name="arrow" size={10} />
                </button>
                {task.plan ? (
                  <button className="link-btn" onClick={() => setTrace(true)}>
                    Trace <Icon name="arrow" size={10} />
                  </button>
                ) : null}
                <button className="link-btn" onClick={() => navigate('/tasks?q=' + encodeURIComponent(task.id))}>
                  All tasks <Icon name="arrow" size={10} />
                </button>
              </div>
              {trace && task.plan ? <TraceDrawer taskId={task.id} onClose={() => setTrace(false)} /> : null}
              <RecentActions currentId={task.id} />
              {task.status === 'Failed' ? (
                <div className="summary-box" style={{ background: '#fff5f4', borderColor: '#f6d5d1' }}>
                  <strong style={{ color: '#b42318' }}>This task failed</strong>
                  <p>Review the failed step and its trace. Earlier completed steps stay intact when a safe retry is available.</p>
                  {!task.workflowId ? (
                    task.retryAvailable
                      ? <button className="btn small" style={{ marginTop: 9 }} disabled={recoveryBusy} onClick={retryFailedStep}><Icon name="refresh" /> {recoveryBusy ? 'Retrying…' : 'Retry failed step'}</button>
                      : <button className="btn small" style={{ marginTop: 9 }} onClick={() => startTask(task.request)}><Icon name="refresh" /> Start a new task</button>
                  ) : null}
                </div>
              ) : null}
              {task.rollbackOptions?.length ? <div className="trace-recovery command-recovery"><strong>Safe rollback available</strong><p>Only unchanged, unpublished drafts created by this run can be removed.</p><button className="btn danger small" disabled={recoveryBusy} onClick={rollbackSafeDrafts}><Icon name="undo" /> Roll back {task.rollbackOptions.length} draft{task.rollbackOptions.length === 1 ? '' : 's'}</button></div> : null}
            </>
          ) : (
            <>
              <div style={{ color: '#9097a5', fontSize: 11, padding: '0 0 14px' }}>{pending ? 'Planning… the steps will appear here in a moment.' : 'The plan and each step will appear here as soon as you start a task.'}</div>
              {pending ? null : <Capabilities />}
            </>
          )}
        </section>
      </div>
    </>
  )
}
