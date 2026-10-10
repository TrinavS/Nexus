import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import Metric from '../components/ui/Metric'
import DemoBanner from '../components/ui/DemoBanner'
import CommandBox from '../components/ui/CommandBox'
import { useDrawer } from '../context/drawer'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const suggestions = [
  { command: 'Generate an invoice for Northstar Studio for $1,240', label: 'Generate an invoice' },
  { command: 'Follow up with last week’s leads', label: 'Follow up with last week’s leads' },
  { command: 'Schedule a team meeting next week', label: 'Schedule a team meeting' },
  { command: 'Summarize pending approvals', label: 'Summarize pending approvals' },
]

export default function Dashboard() {
  const navigate = useNavigate()
  const toast = useToast()
  const { openTask } = useDrawer()
  const { data: stats } = useApi('/api/dashboard/stats')
  const { data: tasksData } = useApi('/api/tasks/?limit=5')
  const { data: agentsData } = useApi('/api/agents')
  const taskRows = tasksData?.tasks ?? []
  const agents = agentsData?.agents ?? []
  const [command, setCommand] = useState('')
  const textareaRef = useRef(null)

  function startTask(text) {
    const value = (text || '').trim()
    if (!value) {
      toast('Add a task description to get started.')
      return
    }
    navigate('/command', { state: { task: value } })
    toast('Task started · Nexus is checking the plan.')
  }

  return (
    <>
      <div className="welcome">
        <div>
          <div className="eyebrow">MONDAY, OCTOBER 12, 2026</div>
          <h1>Good morning. What would you like to automate?</h1>
          <p>Your workspace at a glance. Give Nexus a task and follow every step as it happens.</p>
        </div>
        <span className="date-pill">
          <Icon name="clock" size={12} /> &nbsp; Workspace live
        </span>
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

      <div className="metrics">
        <Metric label="Active Agents" value={stats ? String(stats.activeAgents) : '—'} note={stats ? `of ${stats.totalAgents} agents running` : ''} icon="bot" />
        <Metric label="Tasks Completed" value={stats ? stats.tasksCompleted.toLocaleString() : '—'} note="this month" icon="check" tag={<span className="up">↑ 12%</span>} />
        <Metric label="Pending Approvals" value={stats ? String(stats.pendingApprovals) : '—'} note="need your review" icon="shield" />
        <Metric label="Time Saved" value={stats ? `${stats.timeSavedHours} hrs` : '—'} note="this month" icon="clock" tag={<span className="up">↑ 18%</span>} />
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
              <h2>Active agents</h2>
              <p>Agents working across your workspace</p>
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
                    {a.tasks.toLocaleString()} tasks · {a.last}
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
