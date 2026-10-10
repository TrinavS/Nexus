import { useState } from 'react'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const filterGroups = [
  ['All agents', 'Sales Agent', 'Finance Agent'],
  ['All users', 'Sarah Chen', 'Maya Patel'],
  ['All actions', 'Approval', 'Data access'],
  ['Last 7 days', 'Today', 'Last 30 days'],
  ['All outcomes', 'Success', 'Pending', 'Failed'],
]

export default function Activity() {
  const toast = useToast()
  const [search, setSearch] = useState('')

  const { data, loading, error } = useApi('/api/audit/' + (search.trim() ? '?q=' + encodeURIComponent(search.trim()) : ''))
  const { data: recent } = useApi('/api/audit/?limit=5')
  const rows = data?.events ?? []
  const auditEvents = recent?.events ?? []

  return (
    <>
      <PageHeading
        eyebrow="GOVERNANCE"
        title="Activity & audit logs"
        desc="A traceable record of what agents accessed, which steps they performed, and where people intervened."
      >
        <button className="btn" onClick={() => toast('Audit log exported · Demo only')}>
          <Icon name="file" /> Export logs
        </button>
      </PageHeading>
      <DemoBanner />

      <div className="toolbar">
        <label className="filter-search">
          <Icon name="search" size={14} />
          <input
            id="audit-search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by user, action, resource…"
          />
        </label>
        {filterGroups.map((group) => (
          <select className="select" key={group[0]}>
            {group.map((opt) => (
              <option key={opt}>{opt}</option>
            ))}
          </select>
        ))}
      </div>

      <div className="audit-layout">
        <section className="card audit-table-card">
          <div className="section-heading">
            <div>
              <h2>Event log</h2>
              <p>Immutable demo event history · Most recent first</p>
            </div>
            <Icon name="filter" size={15} />
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>TIMESTAMP</th>
                  <th>USER / AGENT</th>
                  <th>ACTION</th>
                  <th>RESOURCE</th>
                  <th>OUTCOME</th>
                </tr>
              </thead>
              <tbody>
                {(loading || error) && (
                  <tr>
                    <td colSpan={5} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                      {error ? 'Couldn’t reach the Nexus backend: ' + error : 'Loading…'}
                    </td>
                  </tr>
                )}
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td>{r.stamp}</td>
                    <td>{r.actor}</td>
                    <td className="task-name">{r.action}</td>
                    <td>{r.target}</td>
                    <td>
                      <Badge status={r.result} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <aside className="card timeline-card">
          <div className="section-heading">
            <div>
              <h2>Execution trace</h2>
              <p>Task NXS-2048 · Lead follow-up</p>
            </div>
            <button className="btn small">
              <Icon name="more" />
            </button>
          </div>
          {auditEvents.map((e) => (
            <div className="audit-event" key={e.id}>
              <span className="event-marker">
                <Icon name={e.icon} />
              </span>
              <div>
                <div className="event-title">{e.action}</div>
                <div className="event-detail">{e.detail}</div>
                <div className="event-time">{e.time} · {e.agent}</div>
              </div>
            </div>
          ))}
          <div className="notice" style={{ marginTop: 7 }}>
            <Icon name="shield" size={12} /> &nbsp;Human approval was requested. Sending has not occurred.
          </div>
        </aside>
      </div>
    </>
  )
}
