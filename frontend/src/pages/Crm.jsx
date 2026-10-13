import { useState } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import AddContactModal from '../components/crm/AddContactModal'
import StageTag from '../components/crm/StageTag'
import { initials, money } from '../components/crm/crmFormat'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'
import FollowUpQueue from '../components/crm/FollowUpQueue'

const PAGE = 50

export default function Crm() {
  const toast = useToast()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [view, setView] = useState('list')
  const [search, setSearch] = useState('')
  const [stage, setStage] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const [adding, setAdding] = useState(false)
  const openId = params.get('contact') ? Number(params.get('contact')) : null

  const { data: summary } = useApi('/api/crm/summary')
  const { data: stageData } = useApi('/api/crm/stages')
  const stages = stageData?.stages ?? []

  const q = new URLSearchParams()
  if (search.trim()) q.set('q', search.trim())
  if (stage && view === 'list') q.set('stage', stage)
  q.set('limit', view === 'board' ? 500 : limit)
  const { data, loading, error } = useApi('/api/crm/contacts?' + q)
  const contacts = data?.contacts ?? []

  const open = (id) => navigate('/crm/' + id)
  const changed = () => window.dispatchEvent(new Event('nexus:changed'))

  async function removeSamples() {
    if (!window.confirm(`Remove the ${summary.samples} sample contacts? Contacts you added yourself are kept.`)) return
    try {
      const { removed } = await api('/api/crm/sample', { method: 'DELETE' })
      toast(`Removed ${removed} sample contacts.`)
      changed()
    } catch (e) {
      toast(e.message)
    }
  }

  // Older links (inbox, orders, lead recovery) use /crm?contact=ID; they now land on the contact's own page.
  if (openId) return <Navigate to={'/crm/' + openId} replace />

  return (
    <>
      <PageHeading
        eyebrow="CUSTOMERS"
        title="CRM"
        desc="The people and companies your agents work with. Agents read from this list and write back to it, so every email they send and every inquiry they handle lands on the contact’s timeline."
      >
        <button className="btn primary" onClick={() => setAdding(true)}>
          <Icon name="plus" /> Add contact
        </button>
      </PageHeading>

      <div className="metrics">
        <Metric label="Contacts" value={summary ? summary.total.toLocaleString() : '—'} note={summary ? `${summary.addedThisWeek} added this week` : ''} icon="users" />
        <Metric label="Pipeline value" value={summary ? money(summary.pipelineValue) : '—'} note="annual value of open deals with a price" icon="rupee" />
        <Metric label="Active conversations" value={summary ? String(summary.activeConversations) : '—'} note="skipped by follow-up campaigns" icon="mail" />
        <Metric label="Customers" value={summary ? String(summary.byStage.Customer) : '—'} note={summary ? `${summary.byStage.Lost} lost` : ''} icon="check" />
      </div>

      <FollowUpQueue onOpen={open} />

      {summary?.samples ? (
        <div className="crm-sample">
          <span>
            <b>{summary.samples} of these contacts are sample data</b> so the demos work out of the box. Add your own, then remove the samples when you’re ready.
          </span>
          <button className="btn small" onClick={removeSamples}>
            <Icon name="trash" /> Remove sample data
          </button>
        </div>
      ) : null}

      <div className="crm-bar">
        <label className="filter-search">
          <Icon name="search" size={14} />
          <input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setLimit(PAGE)
            }}
            placeholder="Search name, company, email, owner…"
            aria-label="Search contacts"
          />
        </label>
        {view === 'list' ? (
          <select
            className="select"
            value={stage}
            aria-label="Stage"
            onChange={(e) => {
              setStage(e.target.value)
              setLimit(PAGE)
            }}
          >
            <option value="">All stages</option>
            {stages.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        ) : null}
        <span className="spacer" />
        <div className="crm-seg" role="group" aria-label="View">
          <button className={view === 'list' ? 'on' : ''} onClick={() => setView('list')}>
            <Icon name="tasks" size={13} /> List
          </button>
          <button className={view === 'board' ? 'on' : ''} onClick={() => setView('board')}>
            <Icon name="grid" size={13} /> Pipeline
          </button>
        </div>
      </div>

      <LoadState loading={loading} error={error}>
        {view === 'list' ? (
          <section className="card" style={{ padding: 14 }}>
            <div className="table-wrap">
              <table className="crm-table">
                <thead>
                  <tr>
                    <th>CONTACT</th>
                    <th>STAGE</th>
                    <th className="hide-sm">PLAN</th>
                    <th className="hide-sm">OWNER</th>
                    <th>LAST CONTACTED</th>
                    <th className="hide-sm">STATUS</th>
                  </tr>
                </thead>
                <tbody>
                  {contacts.length === 0 ? (
                    <tr>
                      <td colSpan={6} style={{ textAlign: 'center', padding: 36, color: '#9097a5' }}>
                        {search || stage ? 'No contacts match these filters.' : 'No contacts yet. Add one, or let a workflow create leads from incoming inquiries.'}
                      </td>
                    </tr>
                  ) : null}
                  {contacts.map((c) => (
                    <tr className="row" key={c.id} onClick={() => open(c.id)} tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && open(c.id)}>
                      <td>
                        <div className="crm-who">
                          <span className="crm-av">{initials(c.name)}</span>
                          <div>
                            <div className="crm-name">{c.name}</div>
                            <div className="crm-sub">
                              {c.company}
                              {c.email ? ' · ' + c.email : ''}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td>
                        <StageTag stage={c.stage} />
                      </td>
                      <td className="hide-sm">{c.plan ? `${c.plan} · ${money(c.annualPrice)}` : <span className="crm-muted">—</span>}</td>
                      <td className="hide-sm">{c.owner || <span className="crm-muted">—</span>}</td>
                      <td>{c.lastContacted}</td>
                      <td className="hide-sm">{c.activeConversation ? <span className="crm-live">In conversation</span> : <span className="crm-muted">—</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data && contacts.length < data.total ? (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 4px 0', fontSize: 10, color: '#8d94a2' }}>
                <span>
                  Showing {contacts.length} of {data.total}
                </span>
                <button className="btn small" onClick={() => setLimit((l) => l + PAGE)}>
                  Load more
                </button>
              </div>
            ) : null}
          </section>
        ) : (
          <div className="crm-board">
            {stages.map((s) => {
              const col = contacts.filter((c) => c.stage === s)
              const value = col.reduce((sum, c) => sum + (c.annualPrice || 0), 0)
              return (
                <div className="crm-col" key={s}>
                  <div className="crm-col-head">
                    <span>
                      {s} <small>{col.length}</small>
                    </span>
                    <small>{value ? money(value) : ''}</small>
                  </div>
                  {col.length === 0 ? <div className="crm-empty-col">Nobody here</div> : null}
                  {col.map((c) => (
                    <button className="crm-card" key={c.id} onClick={() => open(c.id)}>
                      <div className="crm-name">{c.name}</div>
                      <div className="crm-sub">{c.company}</div>
                      <div className="crm-card-foot">
                        <span>{c.annualPrice != null ? money(c.annualPrice) : c.owner || ''}</span>
                        {c.activeConversation ? <span className="crm-live">Talking</span> : <span>{c.lastContacted}</span>}
                      </div>
                    </button>
                  ))}
                </div>
              )
            })}
          </div>
        )}
      </LoadState>

      {adding ? (
        <AddContactModal
          stages={stages}
          onClose={() => setAdding(false)}
          onCreated={(c) => {
            setAdding(false)
            changed()
            open(c.id)
            toast('Added ' + c.name + '.')
          }}
        />
      ) : null}
    </>
  )
}
