import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import Badge from '../components/ui/Badge'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import AudienceEditor from '../components/marketing/AudienceEditor'
import StepEditor from '../components/marketing/StepEditor'
import { STATUS_LABEL, pct } from '../components/marketing/marketingFormat'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'
import { useAudiencePreview } from '../hooks/useAudiencePreview'
import EvidenceList from '../components/ui/EvidenceList'

const refresh = () => window.dispatchEvent(new Event('nexus:changed'))
const LIVE = ['running', 'pending_approval']

export default function CampaignDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const toast = useToast()
  const { data: server, loading, error } = useApi('/api/marketing/campaigns/' + id, { until: (c) => !LIVE.includes(c.status), intervalMs: 4000 })
  const [draft, setDraft] = useState(null) // unsaved edits: { id, name, goal, audience, steps }
  const [busy, setBusy] = useState(false)

  const view = server ? (draft?.id === server.id ? draft : { id: server.id, name: server.name, goal: server.goal, audience: server.audience, steps: server.steps }) : null
  const dirty = !!server && draft?.id === server.id && JSON.stringify({ ...draft, id: 0 }) !== JSON.stringify({ id: 0, name: server.name, goal: server.goal, audience: server.audience, steps: server.steps })
  const editable = server?.status === 'draft'
  const livePreview = useAudiencePreview(view?.audience ?? { stages: [], owner: '', excludeActive: true })
  const preview = editable ? livePreview : server?.audiencePreview
  const edit = (patch) => setDraft({ ...view, ...patch })

  async function call(path, method = 'POST', body, ok) {
    setBusy(true)
    try {
      const r = await api(`/api/marketing/campaigns/${id}${path}`, { method, body: body ? JSON.stringify(body) : undefined })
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
    const r = await call('', 'PUT', { name: view.name, goal: view.goal, audience: view.audience, steps: view.steps }, 'Campaign saved.')
    if (r) setDraft({ id: r.id, name: r.name, goal: r.goal, audience: r.audience, steps: r.steps })
    return !!r
  }

  async function launch() {
    if (dirty && !(await save())) return
    const r = await call('/launch', 'POST', undefined, 'Sent to a manager for approval. Nothing is emailed until it’s approved.')
    if (r) navigate('/approvals')
  }

  async function remove() {
    if (!window.confirm(`Delete “${server.name}”? Its send history is deleted too.`)) return
    if (await call('', 'DELETE', undefined, 'Campaign deleted.')) navigate('/marketing')
  }

  const s = server?.stats

  return (
    <>
      <button className="link-btn" style={{ paddingLeft: 0, marginBottom: 10 }} onClick={() => navigate('/marketing')}>
        ← All campaigns
      </button>
      <LoadState loading={loading || !server || !view} error={error}>
        {server && view ? (
          <div className="mk-grid">
            {server.reviewNote && editable ? (
              <div className="mk-banner red" role="alert">
                <span>
                  <b>A manager sent this back:</b> “{server.reviewNote}” Make the changes and launch it again.
                </span>
              </div>
            ) : null}
            {server.status === 'pending_approval' ? (
              <div className="mk-banner amber">
                <span>
                  <b>Waiting for a manager.</b> Nothing has been sent. It starts as soon as the request ({server.approvalId}) is approved.
                </span>
                <button className="btn small" onClick={() => navigate('/approvals')}>
                  Open Approvals
                </button>
              </div>
            ) : null}

            <section className="card mk-head">
              <div style={{ flex: 1, minWidth: 240 }}>
                <input className="mk-title" aria-label="Campaign name" value={view.name} disabled={!editable} maxLength={80} onChange={(e) => edit({ name: e.target.value })} />
                <div className="mk-note" style={{ marginTop: 6, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
                  <Badge status={STATUS_LABEL[server.status]} />
                  <span>
                    {server.steps.length} email{server.steps.length === 1 ? '' : 's'} · created {server.created} by {server.createdBy}
                    {server.launched ? ` · launched ${server.launched}` : ''}
                  </span>
                </div>
              </div>
              <div className="mk-actions">
                {editable ? (
                  <>
                    {dirty ? (
                      <button className="btn" disabled={busy} onClick={() => setDraft(null)}>
                        <Icon name="undo" /> Discard
                      </button>
                    ) : null}
                    <button className="btn" disabled={!dirty || busy} onClick={save}>
                      <Icon name="check" /> Save
                    </button>
                    <button className="btn primary" disabled={busy || !preview?.count} onClick={launch} title={preview?.count ? '' : 'Nobody matches the audience'}>
                      <Icon name="shield" /> Launch for approval
                    </button>
                  </>
                ) : null}
                {server.status === 'running' ? (
                  <button className="btn" disabled={busy} onClick={() => call('/pause', 'POST', undefined, 'Campaign paused.')}>
                    Pause
                  </button>
                ) : null}
                {server.status === 'paused' ? (
                  <button className="btn primary" disabled={busy} onClick={() => call('/resume', 'POST', undefined, 'Campaign resumed.')}>
                    Resume
                  </button>
                ) : null}
                {['running', 'paused', 'pending_approval'].includes(server.status) ? (
                  <button
                    className="btn danger"
                    disabled={busy}
                    onClick={() => window.confirm('Cancel this campaign? Contacts who haven’t received every email will not receive the rest.') && call('/cancel', 'POST', undefined, 'Campaign cancelled.')}
                  >
                    Cancel campaign
                  </button>
                ) : null}
                {['draft', 'completed', 'cancelled'].includes(server.status) ? (
                  <button className="btn danger" disabled={busy} onClick={remove}>
                    <Icon name="trash" /> Delete
                  </button>
                ) : null}
              </div>
            </section>
            <EvidenceList items={server.evidence} />

            {s.sent > 0 || !editable ? (
              <section className="card mk-sec">
                <h2>Results</h2>
                <p>Opens, clicks and unsubscribes are simulated in this workspace. They show how reporting works, not real recipient behaviour.</p>
                <div className="mk-tiles">
                  <div className="mk-tile"><b>{server.recipients ?? '—'}</b><span>Recipients</span></div>
                  <div className="mk-tile"><b>{s.sent}</b><span>Emails sent</span></div>
                  <div className="mk-tile"><b>{pct(s.openRate)}</b><span>Opened ({s.opened})</span></div>
                  <div className="mk-tile"><b>{pct(s.clickRate)}</b><span>Clicked ({s.clicked})</span></div>
                  <div className="mk-tile"><b>{s.unsubscribed}</b><span>Unsubscribed</span></div>
                </div>
                {s.sent > 0 ? (
                  <div className="mk-funnel">
                    {server.stepStats.map((st) => (
                      <div className="mk-frow" key={st.step}>
                        <span>Email {st.step}</span>
                        <span className="mk-bar" aria-hidden="true">
                          <i className="o" style={{ width: st.sent ? (st.opened / st.sent) * 100 + '%' : 0 }} />
                          <i className="c" style={{ width: st.sent ? (st.clicked / st.sent) * 100 + '%' : 0 }} />
                        </span>
                        <span className="mk-note">{st.sent} sent · {st.opened} opened · {st.clicked} clicked</span>
                      </div>
                    ))}
                  </div>
                ) : null}
                {server.enrollmentStops.length ? (
                  <div className="mk-note" style={{ marginTop: 10 }}>
                    Stopped early: {server.enrollmentStops.map((x) => `${x.count} (${x.reason.toLowerCase()})`).join(', ')}.
                  </div>
                ) : null}
              </section>
            ) : null}

            <section className="card mk-sec">
              <h2>Who receives it</h2>
              <p>{editable ? 'Choose stages from your CRM. The count updates as you change them.' : 'The audience was fixed when the campaign was submitted for approval.'}</p>
              <AudienceEditor audience={view.audience} editable={editable} onChange={(audience) => edit({ audience })} preview={preview} />
            </section>

            <section className="card mk-sec">
              <h2>The emails</h2>
              <p>
                {editable ? 'Use merge tags like {first_name} and {company}; each recipient sees their own details. An unsubscribe note is added automatically.' : 'These can’t be changed once the campaign is under way.'}
              </p>
              {editable ? (
                <div className="mk-field" style={{ marginTop: 0, marginBottom: 14 }}>
                  <label htmlFor="mk-goal-edit">CAMPAIGN GOAL (USED BY SAFE TEMPLATES)</label>
                  <input id="mk-goal-edit" value={view.goal} maxLength={300} onChange={(e) => edit({ goal: e.target.value })} />
                </div>
              ) : null}
              <StepEditor steps={view.steps} editable={editable} goal={view.goal} onChange={(steps) => edit({ steps })} />
            </section>

            {server.messages.length ? (
              <section className="card mk-sec">
                <h2>Recent sends</h2>
                <p>The latest {server.messages.length} emails. Each one is also on that contact’s CRM timeline.</p>
                <div className="mk-msg head">
                  <span>CONTACT</span>
                  <span>EMAIL</span>
                  <span className="hide-sm">SUBJECT</span>
                  <span className="hide-sm">SENT</span>
                  <span>ENGAGEMENT (SIMULATED)</span>
                </div>
                {server.messages.map((m) => (
                  <div className="mk-msg" key={m.id}>
                    <span>
                      <b style={{ color: 'var(--ink)' }}>{m.contact}</b>
                      <div className="mk-sub">{m.company}</div>
                    </span>
                    <span className="mk-num">#{m.step}</span>
                    <span className="hide-sm" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{m.subject}</span>
                    <span className="mk-sub hide-sm" style={{ marginTop: 0 }}>{m.ago}</span>
                    <span>
                      {m.opened ? <span className="mk-tag o">Opened</span> : null}
                      {m.clicked ? <span className="mk-tag c">Clicked</span> : null}
                      {m.unsubscribed ? <span className="mk-tag u">Unsubscribed</span> : null}
                      {!m.opened && !m.clicked && !m.unsubscribed ? <span className="mk-sub">—</span> : null}
                    </span>
                  </div>
                ))}
              </section>
            ) : null}
          </div>
        ) : null}
      </LoadState>
    </>
  )
}
