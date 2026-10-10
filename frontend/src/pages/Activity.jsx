import { useState } from 'react'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useToast } from '../context/toast'
import { activityRows, auditEvents } from '../data/audit'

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

  const q = search.toLowerCase()
  const rows = activityRows.filter((r) => !q || r.join(' ').toLowerCase().includes(q))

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
                {rows.map((r) => (
                  <tr key={r[0] + r[3]}>
                    <td>{r[0]}</td>
                    <td>{r[1]}</td>
                    <td className="task-name">{r[3]}</td>
                    <td>{r[4]}</td>
                    <td>
                      <Badge status={r[5]} />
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
            <div className="audit-event" key={e[0]}>
              <span className="event-marker">
                <Icon name={e[3]} />
              </span>
              <div>
                <div className="event-title">{e[0]}</div>
                <div className="event-detail">{e[1]}</div>
                <div className="event-time">{e[2]} · Sales Agent</div>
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
