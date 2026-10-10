import { useState } from 'react'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useDrawer } from '../context/drawer'
import { useToast } from '../context/toast'
import { taskRows } from '../data/tasks'

const statuses = ['All statuses', 'In Progress', 'Completed', 'Awaiting approval', 'Failed']

export default function Tasks() {
  const toast = useToast()
  const { openTask } = useDrawer()
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('All statuses')

  const q = search.toLowerCase()
  const filtered = taskRows.filter((t) => {
    const matches = !q || (t.name + ' ' + t.agent + ' ' + t.by).toLowerCase().includes(q)
    return matches && (filter === 'All statuses' || t.status === filter)
  })

  return (
    <>
      <PageHeading
        eyebrow="OPERATIONS"
        title="Task monitor"
        desc="Search, inspect, and retry work across your AI agents."
      >
        <button className="btn" onClick={() => toast('Task records exported · Demo only')}>
          <Icon name="file" /> Export
        </button>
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
        <button className="btn" onClick={() => toast('Additional filters · Demo only')}>
          <Icon name="filter" /> Filters
        </button>
        <span style={{ marginLeft: 'auto', fontSize: 9, color: '#969daa' }}>7 tasks · Updated just now</span>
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
                <th>STARTED AT</th>
                <th>ACTIONS</th>
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={6} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                    No tasks match these filters. Try another search.
                  </td>
                </tr>
              ) : (
                filtered.map((t) => (
                  <tr key={t.name} onClick={() => openTask(t.name)}>
                    <td className="task-name">{t.name}</td>
                    <td>{t.agent}</td>
                    <td>{t.by}</td>
                    <td>
                      <Badge status={t.status} />
                    </td>
                    <td>{t.started}</td>
                    <td>
                      <button
                        className="link-btn"
                        onClick={(e) => {
                          e.stopPropagation()
                          openTask(t.name)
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
