import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import Badge from '../components/ui/Badge'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import RegistrantsPanel from '../components/webinars/RegistrantsPanel'
import { KIND_LABEL, STATUS_LABEL, toInput } from '../components/webinars/webinarFormat'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'
import EvidenceList from '../components/ui/EvidenceList'

const refresh = () => window.dispatchEvent(new Event('nexus:changed'))
const DONE = ['completed', 'cancelled']

export default function WebinarDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const toast = useToast()
  const { data: server, loading, error } = useApi('/api/webinars/' + id, { until: (w) => DONE.includes(w.status), intervalMs: 5000 })
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  const [copyEvidence, setCopyEvidence] = useState([])

  const fromServer = server && { id: server.id, title: server.title, description: server.description, agenda: server.agenda, host: server.host, startAt: toInput(server.startAt), durationMin: server.durationMin, capacity: server.capacity }
  const view = server ? (draft?.id === server.id ? draft : fromServer) : null
  const dirty = !!server && draft?.id === server.id && JSON.stringify(draft) !== JSON.stringify(fromServer)
  const editable = server && !DONE.includes(server.status)
  const edit = (patch) => setDraft({ ...view, ...patch })
  const set = (k) => (e) => edit({ [k]: e.target.value })

  async function call(path, method = 'POST', body, ok) {
    setBusy(true)
    try {
      const r = await api(`/api/webinars/${id}${path}`, { method, body: body ? JSON.stringify(body) : undefined })
      if (ok) toast(ok)
      refresh()
      return r
    } catch (e) {
      toast(e.message)
      return null
    } finally {
      setBusy(false)
    }
  }

  async function save() {
    const body = { ...view, durationMin: Number(view.durationMin), capacity: Number(view.capacity) }
    delete body.id
    const r = await call('', 'PUT', body, 'Saved.')
    if (r) setDraft({ id: r.id, title: r.title, description: r.description, agenda: r.agenda, host: r.host, startAt: toInput(r.startAt), durationMin: r.durationMin, capacity: r.capacity })
    return !!r
  }

  async function writeCopy() {
    setBusy(true)
    try {
      const r = await api('/api/webinars/draft-copy', { method: 'POST', body: JSON.stringify({ topic: view.title }) })
      edit({ description: r.description, agenda: r.agenda })
      setCopyEvidence(r.evidence || [])
      toast(`Prepared with ${r.draftedBy}. Review it, then save.`)
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function invite() {
    const r = await call('/invite', 'POST', undefined, 'Invitation drafted. Review it, then launch it for approval.')
    if (r) navigate('/marketing/' + r.campaignId)
  }

  async function copy(text, what) {
    try {
      await navigator.clipboard.writeText(text)
      toast(what + ' copied.')
    } catch {
      toast('Couldn’t copy. Select the text and copy it manually.')
    }
  }

  const s = server?.stats

  return (
    <>
      <button className="link-btn" style={{ paddingLeft: 0, marginBottom: 10 }} onClick={() => navigate('/webinars')}>
        ← All webinars
      </button>
      <LoadState loading={loading || !server || !view} error={error}>
        {server && view ? (
          <div className="wb-grid">
            {server.startPassed ? (
              <div className="wb-banner amber" role="alert">
                <span><b>The start time has passed.</b> Start the webinar now, or change the time.</span>
              </div>
            ) : null}
            {server.status === 'live' ? (
              <div className="wb-banner blue">
                <span><b>Live now.</b> Mark who attended below. When you end the webinar, everyone left becomes a no-show and the follow-up emails go out.</span>
              </div>
            ) : null}

            <section className="card wb-head">
              <div style={{ flex: 1, minWidth: 240 }}>
                <input className="wb-title" aria-label="Webinar title" value={view.title} disabled={!editable} maxLength={120} onChange={set('title')} />
                <div className="wb-sub" style={{ marginTop: 6, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
                  <Badge status={STATUS_LABEL[server.status]} />
                  <span>{server.start} · {server.durationMin} min · hosted by {server.host}</span>
                </div>
              </div>
              <div className="wb-actions">
                {editable && dirty ? (
                  <>
                    <button className="btn" disabled={busy} onClick={() => setDraft(null)}>
                      <Icon name="undo" /> Discard
                    </button>
                    <button className="btn primary" disabled={busy} onClick={save}>
                      <Icon name="check" /> Save
                    </button>
                  </>
                ) : null}
                {server.status === 'draft' ? (
                  <button className="btn primary" disabled={busy || dirty} title={dirty ? 'Save your changes first' : ''} onClick={() => call('/publish', 'POST', undefined, 'Published. Registration is open.')}>
                    <Icon name="bolt" /> Publish
                  </button>
                ) : null}
                {server.status === 'scheduled' ? (
                  <button className="btn primary" disabled={busy} onClick={() => call('/start', 'POST', undefined, 'The webinar is live.')}>
                    <Icon name="play" /> Start webinar
                  </button>
                ) : null}
                {server.status === 'live' ? (
                  <button className="btn primary" disabled={busy} onClick={() => window.confirm('End the webinar? Anyone not marked as attended becomes a no-show, and follow-up emails are sent.') && call('/end', 'POST', undefined, 'Webinar ended. Follow-ups were sent (demo mode).')}>
                    End webinar
                  </button>
                ) : null}
                {['draft', 'scheduled', 'live'].includes(server.status) && server.status !== 'draft' ? (
                  <button className="btn danger" disabled={busy} onClick={() => window.confirm('Cancel this webinar? Everyone registered is told it is cancelled.') && call('/cancel', 'POST', undefined, 'Webinar cancelled.')}>
                    Cancel webinar
                  </button>
                ) : null}
                {['draft', 'cancelled'].includes(server.status) ? (
                  <button
                    className="btn danger"
                    disabled={busy}
                    onClick={async () => window.confirm('Delete this webinar and its registrants?') && (await call('', 'DELETE', undefined, 'Webinar deleted.')) && navigate('/webinars')}
                  >
                    <Icon name="trash" /> Delete
                  </button>
                ) : null}
              </div>
            </section>
            <EvidenceList items={server.evidence} />

            {server.status !== 'draft' ? (
              <section className="card wb-sec">
                <h2>Share</h2>
                <p>Anyone with this link can register; no login is needed. People who sign up are added to your CRM.</p>
                <div className="wb-field" style={{ marginTop: 0 }}>
                  <label>REGISTRATION PAGE</label>
                  <div className="wb-link">
                    <code>{server.publicUrl}</code>
                    <button className="btn small" onClick={() => copy(server.publicUrl, 'Link')}><Icon name="copy" /> Copy</button>
                    <a className="btn small" href={`/w/${server.slug}`} target="_blank" rel="noreferrer"><Icon name="eye" /> Open</a>
                  </div>
                </div>
                <div className="wb-actions" style={{ marginTop: 14 }}>
                  <a className="btn small" href={`/api/webinars/${server.id}/calendar.ics`} download><Icon name="calendar" /> Calendar file</a>
                  {['scheduled', 'live'].includes(server.status) ? (
                    <button className="btn small primary" disabled={busy} onClick={invite}>
                      <Icon name="mail" /> Invite contacts from the CRM
                    </button>
                  ) : null}
                </div>
                <div className="wb-help">Inviting creates a marketing campaign draft with the link in it. You pick the audience, and a manager approves it before anything is sent.</div>
              </section>
            ) : (
              <div className="wb-banner blue">
                <span>This is a draft, so nothing is public yet. Review the details below, then <b>Publish</b> to open registration and get a shareable link.</span>
              </div>
            )}

            <section className="card wb-sec">
              <h2>Details</h2>
              <p>{editable ? 'What people see on the registration page.' : 'This webinar can no longer be edited.'}</p>
              <div className="wb-field" style={{ marginTop: 0 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <label htmlFor="wd-desc" style={{ margin: 0 }}>DESCRIPTION</label>
                  {editable ? (
                    <button className="btn small" disabled={busy || !view.title.trim()} onClick={writeCopy}>
                      <Icon name="spark" /> Fill safe template
                    </button>
                  ) : null}
                </div>
                <textarea id="wd-desc" style={{ marginTop: 6 }} value={view.description} disabled={!editable} maxLength={2000} onChange={set('description')} />
              </div>
              <div className="wb-field">
                <label htmlFor="wd-agenda">AGENDA</label>
                <textarea id="wd-agenda" value={view.agenda} disabled={!editable} maxLength={2000} onChange={set('agenda')} placeholder="- One line per item" />
              </div>
              <EvidenceList items={copyEvidence.length ? copyEvidence : server.evidence} />
              <div className="wb-two">
                <div className="wb-field">
                  <label htmlFor="wd-start">STARTS</label>
                  <input id="wd-start" type="datetime-local" value={view.startAt} disabled={!editable} onChange={set('startAt')} />
                </div>
                <div className="wb-field">
                  <label htmlFor="wd-dur">LENGTH (MINUTES)</label>
                  <input id="wd-dur" type="number" min="15" max="480" value={view.durationMin} disabled={!editable} onChange={set('durationMin')} />
                </div>
                <div className="wb-field">
                  <label htmlFor="wd-cap">SEATS</label>
                  <input id="wd-cap" type="number" min="1" max={server.attendeeCap} value={view.capacity} disabled={!editable} onChange={set('capacity')} />
                  <div className="wb-help">Your plan allows up to {server.attendeeCap.toLocaleString()}. Extra sign-ups join a waitlist.</div>
                </div>
                <div className="wb-field">
                  <label htmlFor="wd-host">HOST</label>
                  <input id="wd-host" value={view.host} disabled={!editable} maxLength={80} onChange={set('host')} />
                </div>
              </div>
            </section>

            {server.status !== 'draft' ? (
              <section className="card wb-sec">
                <h2>Results</h2>
                <p>{server.status === 'completed' ? 'How it went.' : 'Live numbers. Attendance fills in once the webinar starts.'}</p>
                <div className="wb-tiles">
                  <div className="wb-tile"><b>{s.signedUp}</b><span>Registered · {s.seatsLeft} seats left</span></div>
                  <div className="wb-tile"><b>{s.waitlisted}</b><span>On the waitlist</span></div>
                  <div className="wb-tile"><b>{s.attended}</b><span>Attended{s.avgMinutes ? ` · avg ${s.avgMinutes} min` : ''}</span></div>
                  <div className="wb-tile"><b>{s.attendanceRate == null ? '—' : s.attendanceRate + '%'}</b><span>Attendance rate{s.noShow ? ` · ${s.noShow} no-show` : ''}</span></div>
                </div>
                <div className="wb-chart" aria-label="Registrations over the last 14 days">
                  {s.byDay.map((d) => (
                    <div key={d.date} data-n={d.count} title={`${d.date}: ${d.count}`} style={{ height: `${Math.max(3, (d.count / Math.max(1, ...s.byDay.map((x) => x.count))) * 100)}%` }} />
                  ))}
                </div>
                <div className="wb-axis">
                  <span>{s.byDay[0].date}</span>
                  <span>Registrations per day</span>
                  <span>{s.byDay[s.byDay.length - 1].date}</span>
                </div>
                {s.bySource.length ? (
                  <div style={{ marginTop: 14 }}>
                    <div className="wb-help" style={{ fontWeight: 700 }}>WHERE THEY CAME FROM</div>
                    {s.bySource.map((x) => (
                      <div className="wb-bar" key={x.source}>
                        <span>{x.source}</span>
                        <i style={{ width: Math.max(8, (x.count / s.bySource[0].count) * 200) }} />
                        <span style={{ width: 'auto' }}>{x.count}</span>
                      </div>
                    ))}
                  </div>
                ) : null}
                {s.questions ? <div className="wb-help" style={{ marginTop: 10 }}>{s.questions} question{s.questions === 1 ? '' : 's'} submitted with registrations. They’re shown under each person below.</div> : null}
              </section>
            ) : null}

            {server.status !== 'draft' ? <RegistrantsPanel webinar={server} /> : null}

            {server.emails.length ? (
              <section className="card wb-sec">
                <h2>Emails sent</h2>
                <p>Confirmations, reminders and follow-ups. All simulated: they’re recorded and appear on each contact’s CRM timeline, and they count toward your email allowance.</p>
                {server.emails.map((e) => (
                  <div className="wb-mail" key={e.id}>
                    <span className="wb-kind">{KIND_LABEL[e.kind] ?? e.kind}</span>
                    <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{e.subject}</span>
                    <span className="wb-sub hide-sm" style={{ marginTop: 0 }}>to {e.to}</span>
                    <span className="wb-sub hide-sm" style={{ marginTop: 0 }}>{e.ago}</span>
                  </div>
                ))}
              </section>
            ) : null}

            {['scheduled', 'live'].includes(server.status) ? (
              <section className="card wb-clock">
                <div>
                  <b style={{ fontSize: 11 }}>Test controls</b>
                  <p>There’s no real calendar or audience to wait for. Jump closer to the start to see reminders sent{server.status === 'live' ? ', or simulate who turned up' : ''}.</p>
                </div>
                <div className="btns">
                  {server.status === 'scheduled'
                    ? [1, 3].map((d) => (
                        <button key={d} className="btn" onClick={async () => { const r = await api('/api/webinars/simulate/advance', { method: 'POST', body: JSON.stringify({ days: d }) }).catch((e) => ({ message: e.message })); toast(r.message); refresh() }}>
                          <Icon name="clock" /> +{d} day{d === 1 ? '' : 's'}
                        </button>
                      ))
                    : null}
                  {server.status === 'live' ? (
                    <button className="btn" onClick={async () => { const r = await call('/simulate-attendance', 'POST'); if (r) toast(r.message) }}>
                      <Icon name="users" /> Simulate attendance
                    </button>
                  ) : null}
                </div>
              </section>
            ) : null}
          </div>
        ) : null}
      </LoadState>
    </>
  )
}
