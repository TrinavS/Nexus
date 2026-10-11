import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import Metric from '../components/ui/Metric'
import DemoBanner from '../components/ui/DemoBanner'
import CommandBox from '../components/ui/CommandBox'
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

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

const steps = [
  ['1', 'Give Nexus a task', 'Type it above in plain words. Nexus picks the right agent and plans the steps.', '/command', 'Open Command Center'],
  ['2', 'Approve what’s sensitive', 'Emails, big refunds and large discounts pause for a manager before anything happens.', '/approvals', 'Open Approvals'],
  ['3', 'See exactly what happened', 'Every step, decision and approver is recorded and can be exported.', '/activity', 'Open Activity Logs'],
]

export default function Dashboard() {
  const me = useMe()
  const navigate = useNavigate()
  const { openTask } = useDrawer()
  const { data: stats } = useApi('/api/dashboard/stats')
  const { data: tasksData } = useApi('/api/tasks/?limit=5')
  const { data: agentsData } = useApi('/api/agents')
  const taskRows = tasksData?.tasks ?? []
  const agents = agentsData?.agents ?? []
  const [command, setCommand] = useState('')
  const textareaRef = useRef(null)

  const startTask = useStartTask()

  return (
    <>
      <div className="welcome">
        <div>
          <div className="eyebrow">{new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }).toUpperCase()}</div>
          <h1>
            {greeting()}
            {me.name ? ', ' + me.name.split(' ')[0] : ''}. What would you like to automate?
          </h1>
          <p>Your workspace at a glance. Give Nexus a task and follow every step as it happens.</p>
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

      {stats && stats.totalTasks === 0 ? (
        <section className="card" style={{ padding: 18, marginBottom: 14 }}>
          <div className="section-heading">
            <div>
              <h2>How Nexus works</h2>
              <p>Your workspace is empty. Here’s the whole loop, and every page below is part of it.</p>
            </div>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14 }}>
            {steps.map(([n, title, text, to, cta]) => (
              <div key={n} style={{ display: 'flex', gap: 10 }}>
                <span className="count-pill" style={{ flex: 'none', height: 20, minWidth: 20 }}>{n}</span>
                <div>
                  <div style={{ fontSize: 11, fontWeight: 650 }}>{title}</div>
                  <div style={{ fontSize: 9, color: '#7b8392', lineHeight: 1.5, margin: '4px 0 6px' }}>{text}</div>
                  <button className="link-btn" style={{ paddingLeft: 0 }} onClick={() => navigate(to)}>
                    {cta} <Icon name="arrow" size={10} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <div className="metrics">
        <Metric
          label="Active Agents"
          value={stats ? String(stats.activeAgents) : '—'}
          note={stats ? `of ${stats.totalAgents} agents have work in progress` : ''}
          icon="bot"
          to="/agents"
        />
        <Metric label="Tasks Completed" value={stats ? stats.tasksCompleted.toLocaleString() : '—'} note="this month" icon="check" to="/tasks" />
        <Metric
          label="Pending Approvals"
          value={stats ? String(stats.pendingApprovals) : '—'}
          note={stats?.pendingApprovals ? 'need your review' : 'nothing waiting'}
          icon="shield"
          to="/approvals"
        />
        <Metric
          label="Time Saved"
          value={stats ? (stats.timeSavedMinutes >= 60 ? `${(stats.timeSavedMinutes / 60).toFixed(1)} hrs` : `${stats.timeSavedMinutes} min`) : '—'}
          note={stats ? `estimate · ${stats.minutesPerTask} min per completed task` : ''}
          icon="clock"
        />
      </div>

      <div className="dashboard-grid">
        <section className="card activity-card">
          <div className="section-heading">
            <div>
              <h2>Recent task activity</h2>
              <p>See what your agents have been working on</p>
            </div>
            <button className="link-btn" onClick={() => navigate('/tasks')}>
              All tasks <Icon name="arrow" size={12} />
            </button>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>TASK</th>
                  <th>AGENT</th>
                  <th>STATUS</th>
                  <th>STARTED</th>
                </tr>
              </thead>
              <tbody>
                {taskRows.length === 0 && (
                  <tr>
                    <td colSpan={4} style={{ textAlign: 'center', padding: 28, color: '#9097a5' }}>
                      No tasks yet. Describe one in the box above, or pick a suggestion.
                    </td>
                  </tr>
                )}
                {taskRows.map((t) => (
                  <tr key={t.id} onClick={() => openTask(t.id)}>
                    <td className="task-name">{t.name}</td>
                    <td>{t.agent}</td>
                    <td>
                      <Badge status={t.status} />
                    </td>
                    <td>{t.started}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
        <section className="card agents-card">
          <div className="section-heading">
            <div>
              <h2>Your agents</h2>
              <p>Who is working, and who is free</p>
            </div>
            <button className="link-btn" onClick={() => navigate('/agents')}>
              View all
            </button>
          </div>
          <div className="mini-agent-list">
            {agents.slice(0, 3).map((a) => (
              <div className="mini-agent" key={a.id}>
                <span className={'agent-icon ' + a.color}>
                  <Icon name={a.icon} />
                </span>
                <div>
                  <div className="mini-agent-name">{a.name}</div>
                  <div className="mini-agent-meta">
                    {a.tasks.toLocaleString()} {a.tasks === 1 ? 'task' : 'tasks'} · {a.last}
                  </div>
                </div>
                <span className="agent-state" style={{ color: a.status === 'Idle' ? '#9299a7' : '' }}>
                  {a.status}
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </>
  )
}
