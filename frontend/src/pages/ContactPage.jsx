import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import Badge from '../components/ui/Badge'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import ContactEditor from '../components/crm/ContactEditor'
import NextAction from '../components/crm/NextAction'
import StageTag from '../components/crm/StageTag'
import { money } from '../components/crm/crmFormat'
import { Avatar, Empty, Ring } from '../components/ui/viz'
import { useApi } from '../hooks/useApi'

const KIND_ICON = { note: 'file', email: 'mail', inquiry: 'spark', stage: 'arrow', created: 'plus', webinar: 'calendar', draft: 'mail', task: 'tasks' }
const JOURNEY = ['New lead', 'Qualified', 'Demo scheduled', 'Proposal sent', 'Negotiation', 'Customer']
const TABS = [
  ['summary', 'Summary'],
  ['timeline', 'Timeline'],
  ['work', 'Conversations & orders'],
  ['details', 'Details & notes'],
]

// Where this person is on the way to becoming a customer. Lost contacts get a plain label instead of a made-up position.
function Journey({ stage }) {
  const at = JOURNEY.indexOf(stage)
  if (stage === 'Lost') {
    return (
      <div className="journey lost">
        <b>Marked as lost.</b> Move them back into the pipeline from Details if this changes.
      </div>
    )
  }
  return (
    <ol className="journey" aria-label={`Pipeline stage: ${stage}`}>
      {JOURNEY.map((s, i) => (
        <li key={s} className={i < at ? 'done' : i === at ? 'now' : ''}>
          <i>{i < at ? <Icon name="check" size={11} strokeWidth={3} /> : i + 1}</i>
          <span>{s}</span>
        </li>
      ))}
    </ol>
  )
}

function Attr({ label, children }) {
  return (
    <div className="attr">
      <dt>{label}</dt>
      <dd>{children || <span className="crm-muted">—</span>}</dd>
    </div>
  )
}

export default function ContactPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [tab, setTab] = useState('summary')
  const { data: c, error, loading } = useApi('/api/crm/contacts/' + id)
  const { data: stageData } = useApi('/api/crm/stages')
  const { data: leads } = useApi('/api/predictive/leads?limit=100')
  const { data: churn } = useApi('/api/predictive/churn?limit=100')
  const stages = stageData?.stages ?? []

  const lead = leads?.leads?.find((l) => String(l.id) === String(id))
  const risk = churn?.accounts?.find((l) => String(l.id) === String(id))
  // Open deals show how likely they are to close; paying accounts show how healthy they are (100 minus churn risk).
  const score = lead ? { value: lead.score, label: 'lead score', sub: `Grade ${lead.grade}`, drivers: lead.drivers.map((d) => ({ ...d })), action: lead.action, title: 'Lead score' } : risk ? { value: 100 - risk.risk, label: 'health', sub: `${risk.band} churn risk`, drivers: risk.drivers.map((d) => ({ label: d.label, points: -d.points })), action: risk.action, title: 'Account health' } : null

  return (
    <LoadState loading={loading} error={error}>
      {c ? (
        <>
          <Link className="back-link" to="/crm">
            <Icon name="chevron-left" size={14} /> CRM
          </Link>

          <header className="c360-head card">
            <Avatar name={c.name} size={56} />
            <div className="c360-id">
              <h1>{c.name}</h1>
              <div className="c360-meta">
                <span>{c.company || 'No company'}</span>
                <StageTag stage={c.stage} />
                {c.activeConversation ? <span className="crm-live">In conversation</span> : null}
                {c.marketingOptOut ? <span className="crm-muted">Unsubscribed</span> : null}
                {c.isSample ? <span className="crm-muted">Sample data</span> : null}
              </div>
            </div>
            <dl className="c360-facts">
              <div>
                <dt>Annual value</dt>
                <dd>{c.annualPrice != null ? money(c.annualPrice) : '—'}</dd>
              </div>
              <div>
                <dt>Owner</dt>
                <dd>{c.owner || '—'}</dd>
              </div>
              <div>
                <dt>Last contacted</dt>
                <dd>{c.lastContacted}</dd>
              </div>
            </dl>
          </header>

          <nav className="c360-tabs" aria-label="Contact sections">
            {TABS.map(([k, label]) => (
              <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
                {label}
                {k === 'timeline' && c.activities.length ? <span className="count-pill">{c.activities.length}</span> : null}
                {k === 'work' && c.orders.length + c.conversations.length + c.tasks.length + c.teamTasks.length ? (
                  <span className="count-pill">{c.orders.length + c.conversations.length + c.tasks.length + c.teamTasks.length}</span>
                ) : null}
              </button>
            ))}
          </nav>

          {tab === 'summary' ? (
            <>
              <section className="card pad">
                <div className="section-heading">
                  <div>
                    <h2>Customer journey</h2>
                    <p>Added {c.created}{c.source ? ' · via ' + c.source : ''}</p>
                  </div>
                </div>
                <Journey stage={c.stage} />
                {c.activities.length ? (
                  <ul className="moments">
                    {c.activities.slice(0, 4).map((a) => (
                      <li key={a.id} className={a.kind}>
                        <Icon name={KIND_ICON[a.kind] || 'spark'} size={13} />
                        <span>{a.summary}</span>
                        <small>{a.ago}</small>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </section>

              <div className="c360-grid">
                <div className="c360-col">
                  <NextAction contactId={Number(id)} />
                  <section className="card pad">
                    <div className="section-heading">
                      <div>
                        <h2>Attributes</h2>
                      </div>
                      <button className="link-btn" onClick={() => setTab('details')}>
                        Edit
                      </button>
                    </div>
                    <dl className="attrs">
                      <Attr label="Email">{c.email}</Attr>
                      <Attr label="Phone">{c.phone}</Attr>
                      <Attr label="Plan">{c.plan ? `${c.plan}${c.annualPrice != null ? ' · ' + money(c.annualPrice) + '/yr' : ''}` : ''}</Attr>
                      <Attr label="Source">{c.source}</Attr>
                      <Attr label="Marketing emails">{c.marketingOptOut ? 'Unsubscribed' : 'Subscribed'}</Attr>
                      <Attr label="Added">{c.created}</Attr>
                    </dl>
                  </section>
                </div>

                <div className="c360-col">
                  <section className="card pad">
                    <div className="section-heading">
                      <div>
                        <h2>{score ? score.title : 'Score'}</h2>
                        <p>{score ? 'Explained, not a black box' : 'Appears once this contact is in the open pipeline or is a paying customer'}</p>
                      </div>
                    </div>
                    {score ? (
                      <div className="score-box">
                        <Ring value={score.value} label={score.label} size={112} />
                        <div>
                          <b className="score-sub">{score.sub}</b>
                          <ul className="drivers">
                            {score.drivers.map((d) => (
                              <li key={d.label} className={d.points >= 0 ? 'up' : 'down'}>
                                <span>{d.label}</span>
                                <em>{d.points >= 0 ? '+' : '−'}{Math.abs(d.points)}</em>
                              </li>
                            ))}
                          </ul>
                        </div>
                      </div>
                    ) : (
                      <Empty title="No score yet">Lost contacts and contacts without a plan do not get one.</Empty>
                    )}
                    {score?.action ? <p className="score-action"><Icon name="bolt" size={13} /> {score.action}</p> : null}
                  </section>

                  <section className="card pad">
                    <div className="section-heading">
                      <div>
                        <h2>At a glance</h2>
                      </div>
                    </div>
                    <div className="glance">
                      <button onClick={() => setTab('work')}>
                        <b>{c.orders.length}</b>
                        <span>Orders</span>
                      </button>
                      <button onClick={() => setTab('work')}>
                        <b>{c.conversations.length}</b>
                        <span>Conversations</span>
                      </button>
                      <button onClick={() => setTab('work')}>
                        <b>{c.tasks.length + c.teamTasks.length}</b>
                        <span>Open tasks</span>
                      </button>
                      <button onClick={() => setTab('details')}>
                        <b>{c.notes.length}</b>
                        <span>Notes</span>
                      </button>
                    </div>
                  </section>
                </div>
              </div>
            </>
          ) : null}

          {tab === 'timeline' ? (
            <section className="card pad">
              <div className="section-heading">
                <div>
                  <h2>Timeline</h2>
                  <p>Every email, note, stage change and agent run, newest first.</p>
                </div>
              </div>
              {c.activities.length === 0 ? (
                <Empty title="Nothing has happened yet">Emails, notes and agent actions will appear here as they happen.</Empty>
              ) : (
                <div className="crm-tl">
                  {c.activities.map((a) => (
                    <div className="crm-ev" key={a.id}>
                      <i className={a.kind}>
                        <Icon name={KIND_ICON[a.kind] || 'spark'} />
                      </i>
                      <p>
                        {a.summary}
                        {a.kind === 'draft' ? <span className="nba-tag notsent">Draft · not sent</span> : null}
                      </p>
                      <small>
                        {a.author} · {a.ago}
                        {a.taskId ? (
                          <button className="link-btn" onClick={() => navigate('/command?task=' + a.taskId)}>
                            View run
                          </button>
                        ) : null}
                      </small>
                    </div>
                  ))}
                </div>
              )}
            </section>
          ) : null}

          {tab === 'work' ? (
            <div className="c360-two">
              <section className="card pad">
                <div className="section-heading">
                  <div>
                    <h2>Conversations</h2>
                  </div>
                </div>
                {c.conversations.length === 0 ? <Empty title="No conversations">Messages from any channel will group here.</Empty> : null}
                {c.conversations.map((v) => (
                  <div className="crm-task" key={v.id} onClick={() => navigate('/inbox?c=' + v.id)}>
                    <span>
                      {v.channelLabel} · {v.intentLabel}
                      <span className="crm-sub" style={{ display: 'block' }}>{v.preview} · {v.lastActivity}</span>
                    </span>
                    <Badge status={v.status === 'pending' ? 'Pending' : v.status === 'resolved' ? 'Completed' : 'In Progress'} />
                  </div>
                ))}
              </section>
              <section className="card pad">
                <div className="section-heading">
                  <div>
                    <h2>Orders</h2>
                    <p>{money(c.orders.filter((o) => o.payment === 'Paid').reduce((a, o) => a + o.total, 0))} paid</p>
                  </div>
                </div>
                {c.orders.length === 0 ? <Empty title="No orders">Orders placed by this contact will show here.</Empty> : null}
                {c.orders.map((o) => (
                  <div className="crm-task" key={o.number} onClick={() => navigate('/orders?order=' + o.number)}>
                    <span>
                      {o.number} · {money(o.total)}
                      <span className="crm-sub" style={{ display: 'block' }}>{o.date} · {o.status} · {o.payment}</span>
                    </span>
                    <Badge status={o.payment === 'Paid' ? 'Paid' : o.payment === 'Refunded' ? 'Cancelled' : 'Pending'} />
                  </div>
                ))}
              </section>
              <section className="card pad">
                <div className="section-heading">
                  <div>
                    <h2>Agent runs</h2>
                  </div>
                </div>
                {c.tasks.length === 0 ? <Empty title="No agent runs">Tasks and workflow runs that touched this contact appear here.</Empty> : null}
                {c.tasks.map((t) => (
                  <div className="crm-task" key={t.id} onClick={() => navigate('/command?task=' + t.id)}>
                    <span>{t.name}</span>
                    <Badge status={t.status} />
                  </div>
                ))}
              </section>
              <section className="card pad">
                <div className="section-heading">
                  <div>
                    <h2>Follow-up tasks</h2>
                  </div>
                </div>
                {c.teamTasks.length === 0 ? <Empty title="No follow-ups">Approve a suggested next step and the task lands here.</Empty> : null}
                {c.teamTasks.map((task) => (
                  <div className="crm-task" key={task.id} onClick={() => navigate('/team?task=' + task.id)}>
                    <span>
                      {task.title}
                      <span className="crm-sub" style={{ display: 'block' }}>
                        {task.assignee ? `Assigned to ${task.assignee}` : 'Unassigned'}
                        {task.dueAt ? ` · Due ${new Date(task.dueAt).toLocaleDateString()}` : ''}
                      </span>
                    </span>
                    <Badge status={task.status} />
                  </div>
                ))}
              </section>
            </div>
          ) : null}

          {tab === 'details' ? <ContactEditor key={c.id} c={c} stages={stages} onDeleted={() => navigate('/crm')} /> : null}
        </>
      ) : null}
    </LoadState>
  )
}
