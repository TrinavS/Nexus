import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import Badge from '../components/ui/Badge'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import NewWebinarModal from '../components/webinars/NewWebinarModal'
import { STATUS_LABEL } from '../components/webinars/webinarFormat'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const refresh = () => window.dispatchEvent(new Event('nexus:changed'))

export default function Webinars() {
  const navigate = useNavigate()
  const toast = useToast()
  const { data, loading, error } = useApi('/api/webinars/', { until: () => false, intervalMs: 6000 })
  const { data: summary } = useApi('/api/webinars/summary', { until: () => false, intervalMs: 6000 })
  const [creating, setCreating] = useState(false)
  const items = data?.webinars ?? []
  const scheduled = items.some((w) => w.status === 'scheduled')

  async function advance(days) {
    try {
      const r = await api('/api/webinars/simulate/advance', { method: 'POST', body: JSON.stringify({ days }) })
      toast(r.message)
      refresh()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="GROW"
        title="Webinars"
        desc="Plan a webinar, share a public registration page, and let Nexus handle the confirmations, reminders and follow-ups. Everyone who signs up lands in your CRM."
      >
        <button className="btn primary" onClick={() => setCreating(true)}>
          <Icon name="plus" /> New webinar
        </button>
      </PageHeading>

      <div className="metrics">
        <Metric label="Upcoming" value={summary ? String(summary.upcoming) : '—'} note={summary ? `${summary.total} webinar${summary.total === 1 ? '' : 's'} in total` : ''} icon="calendar" />
        <Metric label="Registrations" value={summary ? summary.registrations.toLocaleString() : '—'} note="people with a seat" icon="users" />
        <Metric label="Attendance rate" value={summary?.attendanceRate == null ? '—' : summary.attendanceRate + '%'} note="across completed webinars" icon="check" />
        <Metric
          label="Webinars this period"
          value={summary ? String(summary.webinarsPeriod) : '—'}
          note={summary ? (summary.webinarLimit == null ? 'unlimited on your plan' : `of ${summary.webinarLimit} on your plan`) : ''}
          icon="clock"
          to="/billing"
        />
      </div>

      <LoadState loading={loading} error={error}>
        <section className="card" style={{ padding: 16 }}>
          {items.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '34px 12px', color: '#7b8392', fontSize: 11, lineHeight: 1.7 }}>
              <b style={{ fontSize: 13, color: 'var(--ink)' }}>No webinars yet</b>
              <br />
              Create one, or ask the Sales Agent in the Command Center: “Plan a webinar about our new reporting dashboard”.
              <br />
              <button className="btn primary small" style={{ marginTop: 12 }} onClick={() => setCreating(true)}>
                <Icon name="plus" /> New webinar
              </button>
            </div>
          ) : (
            <>
              <div className="wb-row head">
                <span>WEBINAR</span>
                <span>STATUS</span>
                <span className="hide-sm">WHEN</span>
                <span className="hide-sm">SEATS</span>
                <span className="hide-sm">ATTENDED</span>
              </div>
              {items.map((w) => (
                <div className="wb-row" key={w.id} role="link" tabIndex={0} onClick={() => navigate('/webinars/' + w.id)} onKeyDown={(e) => e.key === 'Enter' && navigate('/webinars/' + w.id)}>
                  <span>
                    <div className="wb-name">{w.title}</div>
                    <div className="wb-sub">Hosted by {w.host} · {w.durationMin} min</div>
                  </span>
                  <Badge status={STATUS_LABEL[w.status]} />
                  <span className="wb-num hide-sm">{w.start}</span>
                  <span className="wb-num hide-sm">
                    {w.stats.signedUp} / {w.capacity}
                    {w.stats.waitlisted ? <div className="wb-sub">+{w.stats.waitlisted} waiting</div> : null}
                  </span>
                  <span className="wb-num hide-sm">{w.status === 'completed' ? `${w.stats.attended} (${w.stats.attendanceRate ?? 0}%)` : '—'}</span>
                </div>
              ))}
            </>
          )}
        </section>

        {scheduled && summary?.simulated ? (
          <section className="card wb-clock" style={{ marginTop: 14 }}>
            <div>
              <b style={{ fontSize: 11 }}>Test clock</b>
              <p>Reminders go out a day and an hour before a webinar starts, and there’s no real calendar to wait on. Jump ahead to see them sent.</p>
            </div>
            <div className="btns">
              {[1, 3, 7].map((d) => (
                <button key={d} className="btn" onClick={() => advance(d)}>
                  <Icon name="clock" /> +{d} day{d === 1 ? '' : 's'}
                </button>
              ))}
            </div>
          </section>
        ) : null}
      </LoadState>

      {creating ? (
        <NewWebinarModal
          attendeeCap={summary?.attendeeCap}
          onClose={() => setCreating(false)}
          onCreated={(w) => {
            setCreating(false)
            refresh()
            navigate('/webinars/' + w.id)
          }}
        />
      ) : null}
    </>
  )
}
