import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { useApi } from '../hooks/useApi'
import { useToast } from '../context/toast'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'

const STAGES = ['New lead', 'Qualified', 'Demo scheduled', 'Proposal sent', 'Negotiation']
const STATES = ['open', 'reviewed', 'dismissed', 'resolved', 'all']
const formatDate = (value) => value ? new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : 'Not recorded'

function RuleSettings({ rules, onSaved }) {
  const toast = useToast()
  const [form, setForm] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (rules) setForm({ stageDays: { ...rules.stageDays }, highAfterDays: rules.highAfterDays, urgentAfterDays: rules.urgentAfterDays })
  }, [rules?.updatedAt])
  if (!form) return null
  const setStage = (stage, value) => setForm((old) => ({ ...old, stageDays: { ...old.stageDays, [stage]: Number(value) } }))
  async function save(event) {
    event.preventDefault()
    setBusy(true)
    try {
      const updated = await api('/api/recovery/rules', { method: 'PATCH', body: JSON.stringify(form) })
      onSaved(updated)
      window.dispatchEvent(new Event('nexus:changed'))
      toast('Detection rules saved')
    } catch (error) { toast(error.message) } finally { setBusy(false) }
  }
  return <details className="recovery-rules card"><summary><span><b>Detection rules</b><small>Configure how many inactive days trigger the queue and its priority.</small></span><Icon name="down" /></summary>
    <form onSubmit={save}><div className="recovery-rule-grid">{STAGES.map((stage) => <label key={stage}>{stage}<span><input type="number" min="1" max="365" value={form.stageDays[stage]} onChange={(event) => setStage(stage, event.target.value)} /> days</span></label>)}
      <label>High priority after<span><input type="number" min="1" max="365" value={form.highAfterDays} onChange={(event) => setForm({ ...form, highAfterDays: Number(event.target.value) })} /> days</span></label>
      <label>Urgent priority after<span><input type="number" min="1" max="365" value={form.urgentAfterDays} onChange={(event) => setForm({ ...form, urgentAfterDays: Number(event.target.value) })} /> days</span></label>
    </div><p className="recovery-rule-help">Closed stages, active conversations, and leads with an open linked follow-up task are excluded. Late-stage opportunities are high priority once their stage limit is reached.</p><button className="btn primary small" disabled={busy}>{busy ? 'Saving…' : 'Save rules'}</button></form>
  </details>
}

function Evidence({ lead }) {
  if (!lead.eligible) return <div className="recovery-ineligible"><Icon name="shield" /><span>{lead.exclusionReason || 'This lead no longer meets the recovery rules.'}{lead.openTasks?.map((task) => <small key={task.id}>Open task: {task.title} · {task.status.replace('_', ' ')}{task.assignee ? ` · ${task.assignee}` : ''}</small>)}</span></div>
  return <div className="recovery-evidence"><div className="recovery-evidence-title"><Icon name="activity" /><b>Why this lead was flagged</b></div><ul>{lead.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul></div>
}

function LeadCard({ lead, onStatus, onTask, busy }) {
  return <article className="recovery-lead card">
    <div className="recovery-lead-top"><div className="recovery-person"><span className="recovery-avatar">{lead.name.split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase()}</span><div><h2>{lead.name}</h2><p>{lead.company}{lead.email ? ` · ${lead.email}` : ''}</p></div></div><span className={`recovery-priority ${lead.priority || 'none'}`}>{lead.priority || lead.status}</span></div>
    <div className="recovery-facts"><span><small>STAGE</small><b>{lead.stage}</b></span><span><small>OWNER</small><b>{lead.owner || 'Unassigned'}</b></span><span><small>INACTIVE</small><b>{lead.inactiveDays == null ? 'Unknown' : `${lead.inactiveDays} days`}</b></span><span><small>LAST INTERACTION</small><b>{lead.lastInteractionAt ? `${formatDate(lead.lastInteractionAt)} · ${lead.lastInteractionSource}` : `None recorded · added ${formatDate(lead.createdAt)}`}</b></span></div>
    <Evidence lead={lead} />
    {lead.eligible && <div className="recovery-next"><span className="recovery-next-icon"><Icon name="arrow" /></span><span><small>Suggested next action</small><b>{lead.nextAction}</b></span></div>}
    {lead.stateNote && <div className="recovery-state-note">{lead.stateNote} · {lead.stateUpdatedBy || 'Team'}</div>}
    <footer className="recovery-card-actions"><Link className="recovery-open-crm" to={`/crm?contact=${lead.contactId}`}>Open CRM record <Icon name="arrow" /></Link><span className="recovery-action-spacer" />
      {lead.status === 'open' && lead.eligible && <><button disabled={busy} onClick={() => onStatus(lead, 'reviewed')}>Mark reviewed</button><button className="primary" disabled={busy} onClick={() => onTask(lead)}>Create follow-up task</button><button disabled={busy} onClick={() => onStatus(lead, 'dismissed')}>Dismiss</button><button disabled={busy} onClick={() => onStatus(lead, 'resolved')}>Resolve</button></>}
      {lead.status !== 'open' && <><span className="recovery-state-label">{lead.status}</span><button disabled={busy} onClick={() => onStatus(lead, 'open')}>Return to open queue</button>{lead.eligible && <button className="primary" disabled={busy} onClick={() => onTask(lead)}>Create follow-up task</button>}</>}
    </footer>
  </article>
}

export default function LeadRecovery() {
  const toast = useToast()
  const [status, setStatus] = useState('open')
  const [owner, setOwner] = useState('all')
  const [stage, setStage] = useState('all')
  const [priority, setPriority] = useState('all')
  const [minDays, setMinDays] = useState('all')
  const [busyId, setBusyId] = useState(null)
  const [rulesOverride, setRulesOverride] = useState(null)
  const query = useMemo(() => {
    const params = new URLSearchParams({ status, owner, stage, priority, minDays })
    return `/api/recovery/queue?${params}`
  }, [status, owner, stage, priority, minDays])
  const { data, loading, error } = useApi(query, { until: () => false, intervalMs: 5000 })
  const rules = rulesOverride || data?.rules
  useEffect(() => { if (data?.rules) setRulesOverride(null) }, [data?.rules?.updatedAt])

  async function changeStatus(lead, nextStatus) {
    setBusyId(lead.contactId)
    try {
      await api(`/api/recovery/${lead.contactId}/status`, { method: 'POST', body: JSON.stringify({ status: nextStatus }) })
      toast(nextStatus === 'open' ? 'Lead returned to the open queue' : `Lead marked ${nextStatus}`)
      window.dispatchEvent(new Event('nexus:changed'))
    } catch (error) { toast(error.message) } finally { setBusyId(null) }
  }

  async function createTask(lead) {
    setBusyId(lead.contactId)
    try {
      await api(`/api/recovery/${lead.contactId}/task`, { method: 'POST', body: JSON.stringify({}) })
      toast('Follow-up task created and linked to the CRM lead')
      window.dispatchEvent(new Event('nexus:changed'))
    } catch (error) { toast(error.message) } finally { setBusyId(null) }
  }

  const leads = data?.leads || []
  const counts = data?.counts || {}
  const rulesValue = rulesOverride || data?.rules
  const ownerOptions = data?.owners || []

  return <div className="page recovery-page">
    <PageHeading eyebrow="CUSTOMERS · SALES RECOVERY" title="Forgotten leads" desc="Find open opportunities that have gone quiet, with the CRM evidence and follow-up state in view.">
      <Link className="btn" to="/crm"><Icon name="users" /> Open CRM</Link>
    </PageHeading>
    <div className="recovery-metrics">
      <Metric label="Needs attention" value={counts.open ?? '—'} note="Eligible, not yet reviewed" icon="activity" />
      <Metric label="Reviewed" value={counts.reviewed ?? '—'} note="Still tracked in recovery" icon="eye" />
      <Metric label="High / urgent" value={leads.filter((lead) => lead.eligible && ['high', 'urgent'].includes(lead.priority)).length} note="Using current filters" icon="bolt" />
      <Metric label="Dismissed or resolved" value={(counts.dismissed || 0) + (counts.resolved || 0)} note="Recovery history" icon="check" />
    </div>
    {rulesValue && <RuleSettings rules={rulesValue} onSaved={setRulesOverride} />}
    <div className="recovery-toolbar"><div className="recovery-state-tabs" role="tablist" aria-label="Recovery queue status">{STATES.map((value) => <button key={value} className={status === value ? 'active' : ''} onClick={() => setStatus(value)}>{value === 'all' ? 'All history' : value[0].toUpperCase() + value.slice(1)}{value !== 'all' && <small>{counts[value] ?? 0}</small>}</button>)}</div>
      <select aria-label="Filter by owner" value={owner} onChange={(event) => setOwner(event.target.value)}><option value="all">All owners</option>{ownerOptions.map((value) => <option key={value} value={value}>{value}</option>)}</select>
      <select aria-label="Filter by lead stage" value={stage} onChange={(event) => setStage(event.target.value)}><option value="all">All stages</option>{STAGES.map((value) => <option key={value}>{value}</option>)}<option>Customer</option><option>Lost</option></select>
      <select aria-label="Filter by priority" value={priority} onChange={(event) => setPriority(event.target.value)}><option value="all">All priorities</option><option value="urgent">Urgent</option><option value="high">High</option><option value="medium">Medium</option></select>
      <select aria-label="Filter by inactivity period" value={minDays} onChange={(event) => setMinDays(event.target.value)}><option value="all">Any inactivity</option><option value="7">7+ days</option><option value="14">14+ days</option><option value="30">30+ days</option><option value="60">60+ days</option></select>
    </div>
    <LoadState loading={loading} error={error}><div className="recovery-list">{leads.map((lead) => <LeadCard key={lead.contactId} lead={lead} onStatus={changeStatus} onTask={createTask} busy={busyId === lead.contactId} />)}{leads.length === 0 && <div className="card recovery-empty"><span><Icon name="check" /></span><h2>{status === 'open' ? 'No forgotten leads right now' : `No ${status === 'all' ? 'recovery history' : status + ' leads'} match these filters`}</h2><p>The queue recalculates from CRM stages, recorded interactions, open conversations, and linked team tasks.</p></div>}</div></LoadState>
    {data?.generatedAt && <p className="recovery-updated">Rules checked {new Date(data.generatedAt).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' })} · refreshes automatically when CRM or task data changes</p>}
  </div>
}
