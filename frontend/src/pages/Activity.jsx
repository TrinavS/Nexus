import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const SINCE = [
  ['', 'All time'],
  ['today', 'Today'],
  ['7d', 'Last 7 days'],
  ['30d', 'Last 30 days'],
]
const PAGE = 25

const traceNotice = {
  'Awaiting approval': 'Human approval was requested. Nothing past that step has run.',
  Completed: 'Task completed. Every step above was recorded.',
  Rejected: 'The request was rejected. Remaining steps were skipped and nothing was sent.',
  Failed: 'The task failed. The reason is recorded above.',
  'In Progress': 'This task is still running.',
}

function Select({ value, onChange, all, options }) {
  return (
    <select className="select" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{all}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  )
}

export default function Activity() {
  const toast = useToast()
  const [search, setSearch] = useState('')
  const [f, setF] = useState({ agent: '', actor: '', category: '', since: '7d', result: '' })
  const [limit, setLimit] = useState(PAGE)
  const [params] = useSearchParams()
  const [picked, setPicked] = useState(params.get('task'))
  const set = (key) => (value) => {
    setF((prev) => ({ ...prev, [key]: value }))
    setLimit(PAGE)
  }

  const filterQuery = new URLSearchParams({ ...f, q: search.trim() })
  for (const [k, v] of [...filterQuery]) if (!v) filterQuery.delete(k)
  const { data, loading, error } = useApi(`/api/audit/?${filterQuery}&limit=${limit}`)
  const { data: options } = useApi('/api/audit/filters')
  const { data: latest } = useApi('/api/audit/?limit=1')
  const { data: integrity, error: integrityError } = useApi('/api/audit/integrity')

  const rows = data?.events ?? []
  const total = data?.total ?? 0
  const traceId = picked || latest?.events[0]?.taskId || null
  const { data: trace } = useApi(traceId ? `/api/audit/?task=${traceId}&order=asc&limit=100` : null)
  const { data: traceTask } = useApi(traceId ? `/api/tasks/${traceId}` : null)
  const traceEvents = trace?.events ?? []

  const opts = (list) => (list ?? []).map((v) => ({ value: v, label: v }))

  return (
    <>
      <PageHeading
        eyebrow="GOVERNANCE"
        title="Activity & audit logs"
        desc="A traceable record of what agents accessed, which steps they performed, and where people intervened."
      >
        <button
          className="btn"
          onClick={() => {
            window.location.href = `/api/audit/export?${filterQuery}`
            toast('Exporting the filtered audit log…')
          }}
        >
          <Icon name="file" /> Export logs
        </button>
      </PageHeading>
      <DemoBanner />

      <div className={'audit-integrity ' + (integrity?.valid ? 'verified' : integrityError || integrity ? 'issue' : '')} role="status">
        <Icon name={integrity?.valid ? 'shield' : 'close'} size={14} />
        <div>
          <strong>{integrity?.valid ? 'Audit chain verified' : integrityError ? 'Audit integrity unavailable' : integrity ? `Audit integrity issue at event ${integrity.firstInvalidId}` : 'Checking audit integrity…'}</strong>
          <small>{integrity?.valid ? `${integrity.checkedEvents} events checked · ${integrity.algorithm} chained · edits and deletes blocked` : integrityError ? integrityError : 'The event chain is being checked.'}</small>
        </div>
      </div>

      <div className="toolbar">
        <label className="filter-search">
          <Icon name="search" size={14} />
          <input
            id="audit-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setLimit(PAGE)
            }}
            placeholder="Search by user, action, resource…"
          />
        </label>
        <Select value={f.agent} onChange={set('agent')} all="All agents" options={opts(options?.agents)} />
        <Select value={f.actor} onChange={set('actor')} all="All users" options={opts(options?.actors)} />
        <Select
          value={f.category}
          onChange={set('category')}
          all="All actions"
          options={(options?.categories ?? []).map((c) => ({ value: c.id, label: c.label }))}
        />
        <Select value={f.since} onChange={set('since')} all="All time" options={SINCE.filter(([v]) => v).map(([value, label]) => ({ value, label }))} />
        <Select value={f.result} onChange={set('result')} all="All outcomes" options={opts(options?.results)} />
      </div>

      <div className="audit-layout">
        <section className="card audit-table-card">
          <div className="section-heading">
            <div>
              <h2>Event log</h2>
              <p>Append-only event history · Most recent first · Click a row to trace its task</p>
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
                {!loading && !error && rows.length === 0 && (
                  <tr>
                    <td colSpan={5} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                      {total === 0 && !search && Object.values(f).every((v) => !v || v === '7d')
                        ? 'No activity yet. Every step an agent takes and every decision a person makes will be recorded here.'
                        : 'No events match these filters.'}
                    </td>
                  </tr>
                )}
                {rows.map((r) => (
                  <tr
                    key={r.id}
                    onClick={() => r.taskId && setPicked(r.taskId)}
                    style={{ background: r.taskId && r.taskId === traceId ? '#f6f4ff' : undefined, cursor: r.taskId ? 'pointer' : 'default' }}
                  >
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
          {!error && total > 0 ? (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '10px 4px 0', fontSize: 9, color: '#8d94a2' }}>
              <span>
                Showing {rows.length} of {total} events
              </span>
              {rows.length < total ? (
                <button className="btn small" onClick={() => setLimit((l) => l + PAGE)}>
                  Load more
                </button>
              ) : null}
            </div>
          ) : null}
        </section>

        <aside className="card timeline-card">
          <div className="section-heading">
            <div>
              <h2>Execution trace</h2>
              <p>{traceId ? `Task ${traceId} · ${traceTask?.name ?? '…'}` : 'Nothing to trace yet'}</p>
            </div>
          </div>
          {!traceId ? (
            <div style={{ fontSize: 10, color: '#9097a5', lineHeight: 1.5 }}>
              Run a task, then click any event in the log to follow that task step by step.
            </div>
          ) : null}
          {traceEvents.map((e) => (
            <div className="audit-event" key={e.id}>
              <span className="event-marker">
                <Icon name={e.icon} />
              </span>
              <div>
                <div className="event-title">{e.action}</div>
                <div className="event-detail">{e.detail}</div>
                <div className="event-time">
                  {e.time} · {e.agent}
                </div>
                {e.eventHash ? <div className="audit-hash">SHA-256 · {e.eventHash}</div> : null}
              </div>
            </div>
          ))}
          {traceTask ? (
            <div className="notice" style={{ marginTop: 7 }}>
              <Icon name="shield" size={12} /> &nbsp;{traceNotice[traceTask.status] ?? ''}
            </div>
          ) : null}
        </aside>
      </div>
    </>
  )
}
