import { useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'

const defaultTask =
  'Send follow-up emails to leads from last week. Personalize the message based on their company and where they are in the pipeline.'

function Message({ user, children, time }) {
  return (
    <div className={'message ' + (user ? 'user' : '')}>
      <div className="message-avatar">{user ? 'SC' : <Icon name="spark" size={14} />}</div>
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

function Timeline({ generic }) {
  const items = generic
    ? [
        ['done', 'Checking configured sources', 'Using integrations enabled in this demo workspace', '9:42:06'],
        ['done', 'Reviewing relevant records', 'Applying workspace rules and context', '9:42:08'],
        ['live', 'Preparing the requested action', 'Draft or proposed changes are being assembled', 'In progress'],
        ['', 'Human approval if needed', 'Sensitive actions pause for a manager', 'Pending'],
        ['', 'Proceeding after approval', 'Only runs after all required review', 'Pending'],
      ]
    : [
        ['done', 'Checking CRM', 'Salesforce demo workspace searched', '9:42:06'],
        ['done', 'Reviewing lead records', '12 records matched · 3 excluded by rules', '9:42:08'],
        ['done', 'Drafting follow-up emails', 'Personalized drafts prepared for 9 leads', '9:42:14'],
        ['live', 'Human approval', 'Review required before emails are sent', 'Waiting'],
        ['', 'Sending emails', 'Runs only after approval', 'Pending'],
      ]

  return (
    <div className="timeline">
      {items.map((x) => (
        <div className={'timeline-step ' + x[0]} key={x[1]}>
          <div className="step-dot">{x[0] === 'done' ? <Icon name="check" size={9} /> : null}</div>
          <div className="step-text">
            <div className="step-name">{x[1]}</div>
            <div className="step-detail">{x[2]}</div>
            {x[0] === 'live' ? <div className="step-state">Needs your review</div> : null}
          </div>
          <span className="step-time">{x[3]}</span>
        </div>
      ))}
    </div>
  )
}

export default function CommandCenter() {
  const location = useLocation()
  const navigate = useNavigate()
  const toast = useToast()
  const [task, setTask] = useState(location.state?.task || '')
  const [followUp, setFollowUp] = useState('')
  const followRef = useRef(null)

  const custom = !!task
  const leadTask = !custom || /lead|follow.?up|email/i.test(task)
  const current = task || 'Follow up with last week’s leads'

  function sendFollowUp() {
    const value = followUp.trim()
    if (!value) {
      toast('Add a task description to get started.')
      return
    }
    setTask(value)
    setFollowUp('')
    toast('Task started · Nexus is checking the plan.')
  }

  return (
    <>
      <PageHeading
        eyebrow="NEXUS COMMAND CENTER"
        title="Your AI workspace"
        desc="Describe the outcome. Watch Nexus plan, act, and pause when your approval is needed."
      >
        <button className="btn" onClick={() => toast('Conversation history · Demo only')}>
          <Icon name="clock" /> History
        </button>
        <button className="btn primary" onClick={() => setTask('')}>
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
                <h2>New conversation</h2>
                <p>{leadTask ? 'Sales Agent · CRM access in demo mode' : 'Nexus Agent · Configured demo sources'}</p>
              </div>
            </div>
            <Badge status="In Progress" />
          </div>
          <div className="chat-body">
            <div className="chat-day">TODAY · 9:42 AM</div>
            <Message user time="9:42 AM">
              {task || defaultTask}
            </Message>
            <Message time="9:42 AM">
              {leadTask ? (
                <>
                  I found <strong>12 leads added last week</strong> in the demo CRM. I’ll review their records, prepare relevant
                  drafts, and pause for your approval before anything is sent.
                </>
              ) : (
                <>
                  I’ve translated your request into an execution plan using configured demo sources. I’ll show each step and
                  pause for review before any sensitive action.
                </>
              )}
            </Message>
            <div className="chip-row" style={{ margin: '0 0 16px 35px' }}>
              <button className="suggest-chip" onClick={() => toast('Plan details expanded.')}>
                View plan
              </button>
              <button className="suggest-chip" onClick={() => toast('Sensitive actions pause for review.')}>
                Approval policy
              </button>
            </div>
            <Message time="9:43 AM">
              {leadTask ? (
                <>
                  <strong>Progress update</strong>
                  <br />9 lead records are eligible. 3 were excluded because they already have an active conversation. Drafts
                  are ready for review.
                </>
              ) : (
                <>
                  <strong>Plan ready</strong>
                  <br />
                  Configured sources will be checked and proposed changes prepared. Sensitive actions remain paused for review.
                </>
              )}
            </Message>
          </div>
          <div className="chat-composer">
            <div className="composer-box">
              <textarea
                ref={followRef}
                id="chat-command"
                value={followUp}
                onChange={(e) => setFollowUp(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    sendFollowUp()
                  }
                }}
                placeholder="Ask a follow-up or give another instruction…"
              />
              <div className="composer-bottom">
                <span>Enter to send · Shift + Enter for a new line</span>
                <button className="btn primary small" onClick={sendFollowUp}>
                  <Icon name="send" />
                </button>
              </div>
            </div>
          </div>
        </section>

        <section className="card execution-card">
          <div className="execution-head">
            <div className="execution-agent">
              <span className="agent-icon">
                <Icon name={leadTask ? 'users' : 'spark'} />
              </span>
              <div>
                <div className="execution-agent-name">{leadTask ? 'Sales Agent' : 'Nexus Agent'}</div>
                <div className="execution-agent-meta">Task NXS-2048 · Running now</div>
              </div>
            </div>
            <Icon name="more" />
          </div>
          <div className="task-current">
            <div className="task-current-label">Current task</div>
            <div className="task-current-title">{current}</div>
            <div className="task-current-time">
              <Icon name="clock" size={10} /> &nbsp; Started 9:42 AM · Estimated 1 min
            </div>
          </div>
          <div className="section-heading">
            <div>
              <h2>Execution timeline</h2>
              <p>Each step is visible and auditable</p>
            </div>
            <span style={{ fontSize: 8, color: '#777f8e' }}>3 of 5 steps</span>
          </div>
          <Timeline generic={!leadTask} />
          <div className="summary-box">
            <strong>
              <Icon name="shield" size={12} /> &nbsp; Approval required before proceeding
            </strong>
            <p>
              {leadTask
                ? '9 personalized messages are drafted. Nothing will be sent until a manager reviews and approves them.'
                : 'A proposed plan is ready. External or sensitive actions remain paused until a manager reviews and approves them.'}
            </p>
            <button className="btn success small" style={{ marginTop: 9 }} onClick={() => navigate('/approvals')}>
              Review pending approval <Icon name="arrow" size={11} />
            </button>
          </div>
        </section>
      </div>
    </>
  )
}
