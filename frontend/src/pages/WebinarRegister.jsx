import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import { useApi } from '../hooks/useApi'

// The public registration page: no sidebar, no sign-in. It only ever sees what the public endpoints return.
export default function WebinarRegister() {
  const { slug } = useParams()
  const { data: w, loading, error } = useApi('/api/public/webinars/' + slug, { until: () => false, intervalMs: 15000 })
  const [f, setF] = useState({ name: '', email: '', company: '', question: '' })
  const [result, setResult] = useState(null)
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setProblem(null)
    try {
      setResult(await api(`/api/public/webinars/${slug}/register`, { method: 'POST', body: JSON.stringify(f) }))
    } catch (err) {
      setProblem(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="wr-page">
      <div className="wr-brand">
        <Icon name="nexus" size={20} /> NEXUS
      </div>
      <div className="wr-card">
        {loading ? <p className="wr-desc">Loading…</p> : null}
        {error ? (
          <div>
            <p className="wr-eyebrow">WEBINAR</p>
            <h1>This webinar isn’t available</h1>
            <p className="wr-desc" style={{ marginTop: 10 }}>The link may be wrong, or the webinar hasn’t been published yet.</p>
          </div>
        ) : null}
        {w ? (
          <>
            <div>
              <p className="wr-eyebrow">FREE WEBINAR</p>
              <h1>{w.title}</h1>
              <div className="wr-meta">
                <span><Icon name="calendar" size={14} /> {w.start}</span>
                <span><Icon name="clock" size={14} /> {w.durationMin} minutes</span>
                <span><Icon name="users" size={14} /> Hosted by {w.host}</span>
              </div>
            </div>
            {w.description ? <p className="wr-desc">{w.description}</p> : null}
            {w.agenda ? (
              <div>
                <h2>WHAT WE’LL COVER</h2>
                <p className="wr-agenda">{w.agenda}</p>
              </div>
            ) : null}

            {w.status === 'cancelled' ? <div className="wr-ok" style={{ borderColor: '#f4cdd2', background: '#fff5f5', color: '#9e2f40' }}><b>This webinar has been cancelled.</b>If you were registered, we’ve emailed you.</div> : null}
            {w.status === 'completed' ? <div className="wr-ok" style={{ borderColor: '#e3e5ec', background: '#fbfbfd', color: '#4b5363' }}><b>This webinar has ended.</b>Thanks to everyone who joined.</div> : null}

            {['scheduled', 'live'].includes(w.status) ? (
              result ? (
                <div className="wr-ok" role="status">
                  <b>{result.outcome === 'waitlisted' ? 'You’re on the waitlist' : 'You’re in'}</b>
                  {result.message}
                  <div style={{ marginTop: 12 }}>
                    <a className="btn" href={`/api/public/webinars/${slug}/calendar.ics`} download>
                      <Icon name="calendar" /> Add to calendar
                    </a>
                  </div>
                </div>
              ) : (
                <form className="wr-form" onSubmit={submit}>
                  {w.full ? (
                    <p className="wr-note" style={{ marginTop: 0, marginBottom: 12 }}><span className="wr-spots">Full</span> &nbsp;Join the waitlist and we’ll email you if a seat opens up.</p>
                  ) : w.spotsLeft <= 10 ? (
                    <p className="wr-note" style={{ marginTop: 0, marginBottom: 12 }}><span className="wr-spots">{w.spotsLeft} seat{w.spotsLeft === 1 ? '' : 's'} left</span></p>
                  ) : null}
                  <label htmlFor="r-name">Your name</label>
                  <input id="r-name" value={f.name} maxLength={80} required onChange={set('name')} autoComplete="name" />
                  <label htmlFor="r-email">Work email</label>
                  <input id="r-email" type="email" value={f.email} maxLength={120} required onChange={set('email')} autoComplete="email" />
                  <label htmlFor="r-company">Company (optional)</label>
                  <input id="r-company" value={f.company} maxLength={80} onChange={set('company')} autoComplete="organization" />
                  <label htmlFor="r-q">A question for the host (optional)</label>
                  <textarea id="r-q" value={f.question} maxLength={500} onChange={set('question')} />
                  {problem ? <div className="wr-err" role="alert">{problem}</div> : null}
                  <button className="btn primary" type="submit" disabled={busy || !f.name.trim() || !f.email.trim()}>
                    {busy ? 'Saving…' : w.full ? 'Join the waitlist' : 'Reserve my seat'}
                  </button>
                  <p className="wr-note">We’ll email you the joining link and a reminder. Your details are used only for this webinar and follow-up about it.</p>
                </form>
              )
            ) : null}
          </>
        ) : null}
      </div>
    </main>
  )
}
