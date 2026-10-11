import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useDrawer } from '../context/drawer'
import { useApi } from '../hooks/useApi'

const statuses = ['All statuses', 'In Progress', 'Completed', 'Awaiting input', 'Awaiting review', 'Awaiting approval', 'Rejected', 'Failed']

export default function Tasks() {
  const { data: agentList } = useApi('/api/agents')
  const [agent, setAgent] = useState('')
  const { openTask } = useDrawer()
  const [urlParams] = useSearchParams()
  const [search, setSearch] = useState(urlParams.get('q') || '')
  const [filter, setFilter] = useState('All statuses')

  const params = new URLSearchParams()
  if (search.trim()) params.set('q', search.trim())
  if (filter !== 'All statuses') params.set('status', filter)
  if (agent) params.set('agent', agent)
  const { data, loading, error } = useApi('/api/tasks/?' + params, { until: () => false, intervalMs: 5000 })
  const filtered = data?.tasks ?? []

  return (
    <>
      <PageHeading
        eyebrow="OPERATIONS"
        title="Task monitor"
        desc="Monitor live runs, follow each execution trace, and recover safely when a step fails."
      >
        <a className="btn" href={`/api/tasks/export?${params}`} download>
          <Icon name="file" /> Export CSV
        </a>
      </PageHeading>
      <DemoBanner />

      <div className="toolbar">
        <label className="filter-search">
          <Icon name="search" size={14} />
          <input
            id="task-search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search tasks, agents, people…"
          />
        </label>
        <select className="select" id="task-filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
          {statuses.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select className="select" aria-label="Agent" value={agent} onChange={(e) => setAgent(e.target.value)}>
          <option value="">All agents</option>
          {(agentList?.agents ?? []).map((a) => (
            <option key={a.id}>{a.name}</option>
          ))}
          <option>Nexus Agent</option>
        </select>
        <span style={{ marginLeft: 'auto', fontSize: 9, color: '#969daa' }}>{filtered.length} tasks</span>
      </div>

      <section className="card" style={{ padding: 14 }}>
        <div className="table-wrap">
          <table className="data-table" id="tasks-table">
            <thead>
              <tr>
                <th>TASK NAME</th>
                <th>AGENT</th>
                <th>CREATED BY</th>
                <th>STATUS</th>
                <th>PROGRESS</th>
                <th>STARTED AT</th>
                <th>ACTIONS</th>
              </tr>
            </thead>
            <tbody>
              {loading || error ? (
                <tr>
                  <td colSpan={7} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                    {error ? 'Couldn’t reach the Nexus backend: ' + error : 'Loading…'}
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                    {search || filter !== 'All statuses'
                      ? 'No tasks match these filters. Try another search.'
                      : 'No tasks yet. Start one from the Dashboard or the Command Center and it will show up here.'}
                  </td>
                </tr>
              ) : (
                filtered.map((t) => (
                  <tr key={t.id} onClick={() => openTask(t.id)}>
                    <td className="task-name">{t.name}</td>
                    <td>{t.agent}</td>
                    <td>{t.by}</td>
                    <td>
                      <Badge status={t.status} />
                    </td>
                    <td><div className="task-list-progress"><div><span>{t.progress?.done ?? 0}/{t.progress?.total ?? 0}</span><small>{t.progress?.percent ?? 0}%</small></div><i><b style={{ width: `${t.progress?.percent ?? 0}%` }} /></i></div></td>
                    <td>{t.started}</td>
                    <td>
                      <button
                        className="link-btn"
                        onClick={(e) => {
                          e.stopPropagation()
                          openTask(t.id)
                        }}
                      >
                        View details
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}
