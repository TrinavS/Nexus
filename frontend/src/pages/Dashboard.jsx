import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import DemoBanner from '../components/ui/DemoBanner'
import CommandBox from '../components/ui/CommandBox'
import TrajectoryChart from '../components/analytics/TrajectoryChart'
import { Avatar, Bar, Delta, Empty, Ring, Sparkline } from '../components/ui/viz'
import { useDrawer } from '../context/drawer'
import { useApi } from '../hooks/useApi'
import { useMe } from '../hooks/useMe'
import { useStartTask } from '../hooks/useStartTask'

const suggestions = [
  { command: 'Generate an invoice for Northstar Studio for ₹1,240', label: 'Generate an invoice' },
  { command: 'Follow up with last week’s leads', label: 'Follow up with last week’s leads' },
  { command: 'Schedule a team meeting next week', label: 'Schedule a team meeting' },
  { command: 'Summarize pending approvals', label: 'Summarize pending approvals' },
]

const money = (v) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(Number(v) || 0)
const compact = (v) => {
  const n = Number(v) || 0
  if (Math.abs(n) >= 1e7) return '₹' + +(n / 1e7).toFixed(1) + 'Cr'
  if (Math.abs(n) >= 1e5) return '₹' + +(n / 1e5).toFixed(1) + 'L'
  if (Math.abs(n) >= 1e3) return '₹' + +(n / 1e3).toFixed(1) + 'k'
  return '₹' + Math.round(n)
}
const series = (s) => (s || []).map((p) => p.value)

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

// One headline number: label, value, how it moved, and a trend line. The whole tile links to the page behind it.
function Kpi({ label, value, note, delta, goodWhenUp, spark, color, to, tone }) {
  const navigate = useNavigate()
  return (
    <div
      className={'kpi card' + (tone ? ' ' + tone : '')}
      role="link"
      tabIndex={0}
      onClick={() => navigate(to)}
      onKeyDown={(e) => e.key === 'Enter' && navigate(to)}
    >
      <div className="kpi-label">{label}</div>
      <div className="kpi-main">
        <div className="kpi-value">{value}</div>
        <Sparkline values={spark} color={color} />
      </div>
      <div className="kpi-foot">
        {delta !== undefined ? <Delta change={delta} goodWhenUp={goodWhenUp} /> : null}
        <span>{note}</span>
      </div>
    </div>
  )
}

const toneIcon = { good: 'check', warn: 'alert', bad: 'alert', info: 'bolt', neutral: 'spark' }

export default function Dashboard() {
  const me = useMe()
  const navigate = useNavigate()
  const { openTask } = useDrawer()
  const { data: stats } = useApi('/api/dashboard/stats')
  const { data: ov } = useApi('/api/analytics/overview?days=30', { until: () => false, intervalMs: 20000 })
  const { data: tasksData } = useApi('/api/tasks/?limit=7')
  const { data: agentsData } = useApi('/api/agents')
  const { data: approvalData } = useApi('/api/approvals/?status=pending')
  const { data: nba } = useApi('/api/nba/queue')
  const [command, setCommand] = useState('')
  const textareaRef = useRef(null)
  const startTask = useStartTask()

  const taskRows = tasksData?.tasks ?? []
  const agents = agentsData?.agents ?? []
  const approvals = approvalData?.approvals ?? []
  const followUps = nba?.leads ?? []
  const insights = ov?.insights ?? []
  const wf = ov?.workflows
  const taskCounts = wf?.tasks
  const finished = (taskCounts?.completed ?? 0) + (taskCounts?.failed ?? 0)
  const successRate = finished ? Math.round((taskCounts.completed / finished) * 100) : null
  const attentionCount = approvals.length + followUps.length + (ov?.inbox?.urgentOpen ?? 0)

  return (
    <>
      <div className="d-head">
        <div>
          <div className="eyebrow">{new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }).toUpperCase()}</div>
          <h1>
            {greeting()}
            {me.name ? ', ' + me.name.split(' ')[0] : ''}
          </h1>
          <p>
            {attentionCount
              ? `${attentionCount} ${attentionCount === 1 ? 'thing needs' : 'things need'} you today. Everything else is on track.`
              : 'Nothing needs you right now. Ask Nexus to take something off your plate.'}
          </p>
        </div>
        <div className="head-actions">
          <button className="btn" onClick={() => navigate('/approvals')}>
            <Icon name="check" /> Approvals{approvals.length ? <span className="count-pill">{approvals.length}</span> : null}
          </button>
          <button className="btn primary" onClick={() => navigate('/command')}>
            <Icon name="spark" /> Command Center
          </button>
        </div>
      </div>

      <DemoBanner />

      <CommandBox value={command} onChange={setCommand} onStart={startTask} textareaRef={textareaRef} />
      <div className="chip-row">
        {suggestions.map((s) => (
          <button
            key={s.label}
            className="suggest-chip"
            onClick={() => {
              setCommand(s.command)
              textareaRef.current?.focus()
            }}
          >
            ✦ &nbsp;{s.label}
          </button>
        ))}
      </div>

      <div className="kpis">
        <Kpi
          label="Tasks completed"
          value={stats ? stats.tasksCompleted.toLocaleString() : '—'}
          note={stats ? `${stats.openTasks} open now` : ''}
          delta={wf?.runs?.change}
          spark={series(wf?.completedSeries)}
          color="#21966d"
          to="/tasks"
        />
        <Kpi
          label="Hours saved"
          value={stats ? (stats.timeSavedMinutes / 60).toFixed(1) : '—'}
          note={stats ? `est. ${stats.minutesPerTask} min per task` : ''}
          delta={wf?.hoursSaved?.change}
          spark={series(wf?.completedSeries)}
          color="#7357ff"
          to="/analytics"
        />
        <Kpi
          label="Open pipeline"
          value={ov ? compact(ov.leads.pipelineValue) : '—'}
          note={ov ? `${ov.leads.newLeads.value ?? 0} new leads` : ''}
          delta={ov?.leads?.newLeads?.change}
          spark={series(ov?.leads?.series)}
          color="#4778d3"
          to="/crm"
        />
        <Kpi
          label="Order revenue"
          value={ov ? compact(ov.orders.revenue.value) : '—'}
          note={ov ? `${ov.orders.orders.value ?? 0} orders` : ''}
          delta={ov?.orders?.revenue?.change}
          spark={series(ov?.orders?.series)}
          color="#d19a2a"
          to="/orders"
        />
        <Kpi
          label="Open conversations"
          value={ov ? String(ov.inbox.openNow) : '—'}
          note={ov ? (ov.inbox.urgentOpen ? `${ov.inbox.urgentOpen} urgent` : 'none urgent') : ''}
          spark={series(ov?.inbox?.series)}
          color="#c64b5d"
          to="/inbox"
          tone={ov?.inbox?.urgentOpen ? 'alert' : ''}
        />
      </div>

      <div className="d-grid">
        <div className="d-col">
          <section className="card pad">
            <div className="section-heading">
              <div>
                <h2>Revenue and pipeline</h2>
                <p>What happened, and what the forecast expects next</p>
              </div>
              <button className="link-btn" onClick={() => navigate('/analytics')}>
                Business intelligence <Icon name="arrow" size={12} />
              </button>
            </div>
            <TrajectoryChart />
          </section>

          <section className="card pad">
            <div className="section-heading">
              <div>
                <h2>Recent activity</h2>
                <p>What your agents have been working on</p>
              </div>
              <button className="link-btn" onClick={() => navigate('/tasks')}>
                All tasks <Icon name="arrow" size={12} />
              </button>
            </div>
            {taskRows.length === 0 ? (
              <Empty title="No tasks yet">Describe one in the box above, or pick a suggestion. Nexus will show its plan before it does anything.</Empty>
            ) : (
              <ul className="feed">
                {taskRows.map((t) => (
                  <li key={t.id} onClick={() => openTask(t.id)}>
                    <Avatar name={t.agent} />
                    <div className="feed-main">
                      <b>{t.name}</b>
                      <small>
                        {t.agent} · {t.started}
                      </small>
                    </div>
                    <Badge status={t.status} />
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <div className="d-col">
          <section className="card pad">
            <div className="section-heading">
              <div>
                <h2>Needs your attention</h2>
                <p>{attentionCount ? `${attentionCount} open` : 'All clear'}</p>
              </div>
            </div>
            {attentionCount === 0 && insights.length === 0 ? (
              <Empty title="You’re all caught up">Approvals, follow-ups and urgent messages will show up here.</Empty>
            ) : (
              <ul className="attention">
                {approvals.slice(0, 3).map((a) => (
                  <li key={a.id}>
                    <span className="a-ico warn">
                      <Icon name="shield" size={15} />
                    </span>
                    <div>
                      <b dangerouslySetInnerHTML={{ __html: a.desc }} />
                      <small>
                        {a.agent} · {a.risk} risk · {a.requested}
                      </small>
                    </div>
                    <button className="btn small" onClick={() => navigate('/approvals')}>
                      Review
                    </button>
                  </li>
                ))}
                {followUps.slice(0, 3).map((l) => (
                  <li key={'f' + l.contactId}>
                    <span className="a-ico info">
                      <Icon name="mail" size={15} />
                    </span>
                    <div>
                      <b>Follow up with {l.name}</b>
                      <small>{l.reason || l.stage}</small>
                    </div>
                    <button className="btn small" onClick={() => navigate('/crm')}>
                      Open
                    </button>
                  </li>
                ))}
                {(ov?.inbox?.urgentOpen ?? 0) > 0 ? (
                  <li>
                    <span className="a-ico bad">
                      <Icon name="chat" size={15} />
                    </span>
                    <div>
                      <b>{ov.inbox.urgentOpen} urgent {ov.inbox.urgentOpen === 1 ? 'conversation' : 'conversations'}</b>
                      <small>Waiting in the inbox</small>
                    </div>
                    <button className="btn small" onClick={() => navigate('/inbox')}>
                      Reply
                    </button>
                  </li>
                ) : null}
                {insights.slice(0, 3).map((i, n) => (
                  <li key={'i' + n}>
                    <span className={'a-ico ' + (i.tone === 'good' ? 'good' : i.tone === 'bad' ? 'bad' : 'info')}>
                      <Icon name={toneIcon[i.tone] || 'spark'} size={15} />
                    </span>
                    <div>
                      <b>{i.text}</b>
                      <small>Insight</small>
                    </div>
                    {i.link ? (
                      <button className="btn small" onClick={() => navigate(i.link)}>
                        View
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="card pad">
            <div className="section-heading">
              <div>
                <h2>Automation health</h2>
                <p>Last 30 days</p>
              </div>
            </div>
            <div className="health">
              <Ring value={successRate} label="success" size={104} />
              <dl>
                <div>
                  <dt>Completed</dt>
                  <dd>{taskCounts ? taskCounts.completed : '—'}</dd>
                </div>
                <div>
                  <dt>Awaiting approval</dt>
                  <dd>{taskCounts ? taskCounts.awaiting : '—'}</dd>
                </div>
                <div>
                  <dt>Failed</dt>
                  <dd className={taskCounts?.failed ? 'bad' : ''}>{taskCounts ? taskCounts.failed : '—'}</dd>
                </div>
                <div>
                  <dt>Revenue to date</dt>
                  <dd>{ov ? money(ov.orders.revenue.value) : '—'}</dd>
                </div>
              </dl>
            </div>
          </section>

          <section className="card pad">
            <div className="section-heading">
              <div>
                <h2>Your agents</h2>
                <p>Who is working, and how reliable they are</p>
              </div>
              <button className="link-btn" onClick={() => navigate('/agents')}>
                View all
              </button>
            </div>
            <ul className="agent-rows">
              {agents.map((a) => (
                <li key={a.id}>
                  <span className={'agent-icon ' + a.color}>
                    <Icon name={a.icon} />
                  </span>
                  <div className="ar-main">
                    <div className="ar-top">
                      <b>{a.name}</b>
                      <span className={'ar-state' + (a.status === 'Idle' ? ' idle' : '')}>{a.status}</span>
                    </div>
                    <div className="ar-bar">
                      <Bar value={a.successRate ?? 0} tone={a.successRate == null ? 'grey' : a.successRate >= 90 ? 'green' : a.successRate >= 60 ? 'amber' : 'red'} />
                      <small>{a.successRate == null ? 'no runs yet' : `${Math.round(a.successRate)}% · ${a.tasks} ${a.tasks === 1 ? 'task' : 'tasks'}`}</small>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>
    </>
  )
}
