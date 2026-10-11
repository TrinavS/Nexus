import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import ChannelBadge, { PriorityTag } from '../components/inbox/ChannelBadge'
import ConnectModal from '../components/inbox/ConnectModal'
import Details from '../components/inbox/Details'
import SimulateModal from '../components/inbox/SimulateModal'
import Thread from '../components/inbox/Thread'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const changed = () => window.dispatchEvent(new Event('nexus:changed'))
const VIEWS = [
  ['active', 'Open'],
  ['unassigned', 'Unassigned'],
  ['mine', 'Mine'],
  ['resolved', 'Resolved'],
]

export default function Inbox() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [view, setView] = useState('active')
  const [channel, setChannel] = useState('')
  const [search, setSearch] = useState('')
  const [simulating, setSimulating] = useState(false)
  const [connecting, setConnecting] = useState(false)
  const openId = params.get('c') ? Number(params.get('c')) : null

  const q = new URLSearchParams()
  q.set('status', view === 'resolved' ? 'resolved' : 'active')
  if (view === 'unassigned') q.set('assignee', 'unassigned')
  if (view === 'mine') q.set('assignee', 'me')
  if (channel) q.set('channel', channel)
  if (search.trim()) q.set('q', search.trim())

  const poll = { until: () => false, intervalMs: 5000 }
  const { data: meta } = useApi('/api/inbox/summary', poll)
  const { data: list, loading, error } = useApi('/api/inbox/conversations?' + q, poll)
  const { data: c, error: cError } = useApi(openId ? '/api/inbox/conversations/' + openId : null, { until: () => false, intervalMs: 4000 })
  const items = list?.conversations ?? []

  const open = (id) => setParams(id ? { c: String(id) } : {}, { replace: true })

  // Opening a conversation marks it read
  useEffect(() => {
    if (!openId) return
    api(`/api/inbox/conversations/${openId}/read`, { method: 'POST' }).then(changed).catch(() => {})
  }, [openId])

  async function setStatus(status) {
    try {
      await api('/api/inbox/conversations/' + openId, { method: 'PATCH', body: JSON.stringify({ status }) })
      toast(status === 'resolved' ? 'Resolved. The contact’s “active conversation” flag is cleared if nothing else is open.' : 'Reopened.')
      changed()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="MANAGE"
        title="Inbox"
        desc="Customer conversations are matched to your CRM and triaged with workspace rules. AI reply drafts use safe templates and require a person to review before sending; email uses SMTP when configured. WhatsApp and Facebook Messenger are paused."
      >
        <button className="btn" onClick={() => setConnecting(true)}>
          <Icon name="plug" /> Connect channels
        </button>
        {meta?.simulated ? (
          <button className="btn primary" onClick={() => setSimulating(true)}>
            <Icon name="plus" /> Try an incoming message
          </button>
        ) : null}
      </PageHeading>

      <div className={'metrics ib-metrics' + (openId ? ' hide-on-open' : '')}>
        <Metric label="Open conversations" value={meta ? String(meta.open) : '—'} note={meta ? `${meta.unread} unread` : ''} icon="chat" />
        <Metric label="Unassigned" value={meta ? String(meta.unassigned) : '—'} note={meta ? `${meta.mine} assigned to you` : ''} icon="users" />
        <Metric label="High priority" value={meta ? String(meta.urgent) : '—'} note="high or urgent, still open" icon="bolt" />
        <Metric label="First reply time" value={meta?.avgFirstResponseMin == null ? '—' : meta.avgFirstResponseMin + ' min'} note="average of recent replies" icon="clock" />
      </div>

      <div className="ib-layout">
        <section className={'ib-list card' + (openId ? ' has-open' : '')}>
          <div className="ib-list-head">
            <div className="crm-seg">
              {VIEWS.map(([id, label]) => (
                <button key={id} className={view === id ? 'on' : ''} onClick={() => setView(id)}>
                  {label}
                  {meta && id === 'unassigned' && meta.unassigned ? <span className="count-pill">{meta.unassigned}</span> : null}
                </button>
              ))}
            </div>
            <div className="filter-search">
              <Icon name="search" size={13} />
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search people and messages" aria-label="Search conversations" />
            </div>
            <select className="select" value={channel} onChange={(e) => setChannel(e.target.value)} aria-label="Channel">
              <option value="">All channels{meta ? ` (${meta.open})` : ''}</option>
              {meta?.channels.map((ch) => (
                <option key={ch.id} value={ch.id}>
                  {ch.label}{ch.paused ? ' · paused' : ''} ({meta.byChannel[ch.id]})
                </option>
              ))}
            </select>
          </div>
          <LoadState loading={loading} error={error}>
            {items.length === 0 ? (
              <div className="ib-empty">
                <b>{search || channel || view !== 'active' ? 'No conversations match' : 'Your inbox is empty'}</b>
                {search || channel || view !== 'active' ? (
                  'Try a different filter.'
                ) : (
                  <>
                    Connect a channel and customer messages will appear here.
                    <br />
                    {meta?.simulated ? 'Or send yourself a test message to see how it works.' : null}
                    <br />
                    <button className="btn primary small" style={{ marginTop: 12 }} onClick={() => (meta?.simulated ? setSimulating(true) : setConnecting(true))}>
                      <Icon name="plus" /> {meta?.simulated ? 'Try an incoming message' : 'Connect channels'}
                    </button>
                  </>
                )}
              </div>
            ) : (
              <div className="ib-rows">
                {items.map((x) => (
                  <button key={x.id} className={'ib-row-item' + (x.id === openId ? ' on' : '') + (x.unread ? ' unread' : '')} onClick={() => open(x.id)}>
                    <ChannelBadge channel={x.channel} label={x.channelLabel} />
                    <span className="ib-grow">
                      <span className="ib-top">
                        <b>{x.customerName}</b>
                        <small>{x.lastActivity}</small>
                      </span>
                      <span className="ib-prev">
                        {x.preview.direction === 'outbound' ? 'You: ' : ''}
                        {x.subject ? <em>{x.subject} · </em> : null}
                        {x.preview.text}
                      </span>
                      <span className="ib-meta">
                        <PriorityTag priority={x.priority} />
                        <span className="ib-intent">{x.intentLabel}</span>
                        {x.contact ? <span className="ib-intent crm">{x.contact.company}</span> : <span className="ib-intent none">No CRM match</span>}
                        <span className="ib-assignee">{x.assignee || 'Unassigned'}</span>
                      </span>
                    </span>
                    {x.unread ? <span className="ib-dot" aria-label="Unread" /> : null}
                  </button>
                ))}
              </div>
            )}
          </LoadState>
        </section>

        {openId ? (
          c ? (
            <>
              <div className="ib-main">
                <button className="btn small quiet ib-back" onClick={() => open(null)}>
                  <Icon name="arrow" /> Back to list
                </button>
                <Thread key={c.id} c={c} onStatus={setStatus} emailTransport={meta?.emailTransport} />
              </div>
              {meta ? <Details key={c.id} c={c} meta={meta} onOpen={open} /> : null}
            </>
          ) : (
            <section className="card ib-placeholder">{cError ? `Couldn’t load this conversation: ${cError}` : 'Loading…'}</section>
          )
        ) : (
          <section className="card ib-placeholder">
            <Icon name="chat" size={26} />
            <b>Select a conversation</b>
            Pick one from the list to read the thread, see who they are in your CRM, and reply.
          </section>
        )}
      </div>

      {simulating && meta ? (
        <SimulateModal
          channels={meta.channels}
          onClose={() => setSimulating(false)}
          onSent={(id) => {
            setSimulating(false)
            setView('active')
            setChannel('')
            setSearch('')
            open(id)
            changed()
          }}
        />
      ) : null}
      {connecting ? <ConnectModal onClose={() => setConnecting(false)} /> : null}
    </>
  )
}
