import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import Icon from '../../icons/Icon'
import StageTag from '../crm/StageTag'
import { money } from '../crm/crmFormat'
import { useToast } from '../../context/toast'
import ChannelBadge from './ChannelBadge'
import { PRIORITIES, SENTIMENT_LABEL } from './inboxFormat'
import EvidenceList from '../ui/EvidenceList'

const changed = () => window.dispatchEvent(new Event('nexus:changed'))

export default function Details({ c, meta, onOpen }) {
  const toast = useToast()
  const navigate = useNavigate()
  const [tagsEdit, setTagsEdit] = useState(null)       // null = show what the server has
  const [busy, setBusy] = useState('')
  const [find, setFind] = useState('')
  const [found, setFound] = useState(null)
  const [assignEdit, setAssignEdit] = useState(null)
  const tags = tagsEdit ?? c.tags.join(', ')
  const assignee = assignEdit ?? c.assignee

  async function patch(body, ok) {
    try {
      await api('/api/inbox/conversations/' + c.id, { method: 'PATCH', body: JSON.stringify(body) })
      if (ok) toast(ok)
      changed()
    } catch (e) {
      toast(e.message)
    }
  }

  async function act(key, path, options, ok) {
    setBusy(key)
    try {
      await api(`/api/inbox/conversations/${c.id}/${path}`, options)
      if (ok) toast(ok)
      changed()
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy('')
    }
  }

  async function search() {
    try {
      setFound((await api('/api/crm/contacts?limit=6&q=' + encodeURIComponent(find.trim()))).contacts)
    } catch (e) {
      toast(e.message)
    }
  }

  const saveTags = () => {
    const next = tags.split(',').map((t) => t.trim()).filter(Boolean)
    setTagsEdit(null)
    if (next.join(',') !== c.tags.join(',')) patch({ tags: next }, 'Tags saved.')
  }
  const saveAssignee = () => {
    const next = assignee.trim()
    setAssignEdit(null)
    if (next !== c.assignee) patch({ assignee: next }, next ? `Assigned to ${next}.` : 'Unassigned.')
  }
  const k = c.contact

  return (
    <aside className="ib-side">
      <section className="card ib-box">
        <h3>CUSTOMER</h3>
        {k ? (
          <>
            <div className="ib-person">
              <span className="crm-av">{k.name.split(' ').map((w) => w[0]).slice(0, 2).join('')}</span>
              <div className="ib-grow">
                <div className="crm-name">{k.name}</div>
                <div className="crm-sub">{k.company}</div>
              </div>
              <StageTag stage={k.stage} />
            </div>
            <div className="ib-kv">
              {k.email ? <span>{k.email}</span> : null}
              {k.phone ? <span>{k.phone}</span> : null}
              <span>Owner: {k.owner || 'None'}</span>
              {k.annualPrice != null ? <span>{k.plan || 'Plan'} · {money(k.annualPrice)} / year</span> : null}
              {k.marketingOptOut ? <span>Unsubscribed from marketing</span> : null}
            </div>
            <div className="ib-row">
              <button className="btn small" onClick={() => navigate('/crm?contact=' + k.id)}>
                <Icon name="users" /> Open in CRM
              </button>
              <button className="btn small quiet" onClick={() => act('unlink', 'contact', { method: 'DELETE' }, 'Unlinked from the CRM contact.')} disabled={!!busy}>
                Unlink
              </button>
            </div>
          </>
        ) : (
          <>
            <div className="ib-nomatch">
              <b>Not in your CRM yet</b>
              <span>No contact matched this {c.channel === 'email' ? 'email address' : 'sender'}. Add them as a lead, or link an existing contact.</span>
            </div>
            <div className="ib-row">
              <button className="btn primary small" disabled={!!busy} onClick={() => act('lead', 'lead', { method: 'POST', body: '{}' }, 'Added to the CRM as a new lead.')}>
                <Icon name="plus" /> Add as lead
              </button>
            </div>
            <div className="ib-find">
              <input value={find} placeholder="Find a contact to link…" aria-label="Find a CRM contact" onChange={(e) => setFind(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && find.trim() && search()} />
              <button className="btn small" onClick={search} disabled={!find.trim()}>
                <Icon name="search" />
              </button>
            </div>
            {found?.length === 0 ? <div className="crm-sub">No contacts match “{find}”.</div> : null}
            {found?.map((f) => (
              <button key={f.id} className="ib-pick" onClick={() => act('link', 'contact', { method: 'PUT', body: JSON.stringify({ contactId: f.id }) }, `Linked to ${f.name}.`)}>
                <span>
                  <b>{f.name}</b>
                  <small>{f.company}</small>
                </span>
                <StageTag stage={f.stage} />
              </button>
            ))}
          </>
        )}
      </section>

      <section className="card ib-box">
        <div className="ib-box-head">
          <h3>WORKSPACE TRIAGE</h3>
          <button className="btn small quiet" disabled={!!busy} onClick={() => act('ai', 'analyze', { method: 'POST' }, 'Triage refreshed.')}>
            <Icon name="refresh" /> {busy === 'ai' ? 'Updating…' : 'Re-run'}
          </button>
        </div>
        <p className="ib-summary">{c.summary || 'No summary yet.'}</p>
        <EvidenceList items={c.evidence} />
        <div className="crm-sub">
          By {c.analysedBy || 'built-in rules'} · {SENTIMENT_LABEL[c.sentiment]} tone
        </div>
        <div className="ib-two">
          <div className="crm-field">
            <label htmlFor="ib-intent">Intent</label>
            <select id="ib-intent" value={c.intent} onChange={(e) => patch({ intent: e.target.value })}>
              {meta.intents.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.label}
                </option>
              ))}
            </select>
          </div>
          <div className="crm-field">
            <label htmlFor="ib-pri">Priority</label>
            <select id="ib-pri" value={c.priority} onChange={(e) => patch({ priority: e.target.value })}>
              {PRIORITIES.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </div>
        </div>
        <div className="crm-field">
          <label htmlFor="ib-tags">Tags (comma separated)</label>
          <input id="ib-tags" value={tags} maxLength={120} onChange={(e) => setTagsEdit(e.target.value)} onBlur={saveTags} onKeyDown={(e) => e.key === 'Enter' && e.target.blur()} />
        </div>
        {c.lockedFields.length ? <div className="crm-sub">You set {c.lockedFields.join(', ')} by hand, so the AI won’t change {c.lockedFields.length > 1 ? 'them' : 'it'}.</div> : null}
      </section>

      <section className="card ib-box">
        <h3>ASSIGNMENT</h3>
        <div className="ib-find">
          <input
            list="ib-team"
            value={assignee}
            maxLength={60}
            placeholder="Unassigned"
            aria-label="Assign to"
            onChange={(e) => setAssignEdit(e.target.value)}
            onBlur={saveAssignee}
            onKeyDown={(e) => e.key === 'Enter' && e.target.blur()}
          />
          <datalist id="ib-team">
            {meta.team.map((t) => (
              <option key={t} value={t} />
            ))}
          </datalist>
          {c.assignee !== meta.me ? (
            <button className="btn small" onClick={() => patch({ assignee: meta.me }, 'Assigned to you.')}>
              Assign to me
            </button>
          ) : null}
        </div>
        <div className="crm-sub">
          Started {c.created}
          {c.firstResponseMinutes != null ? ` · first reply after ${c.firstResponseMinutes} min` : ' · no reply yet'}
        </div>
      </section>

      {c.history.length ? (
        <section className="card ib-box">
          <h3>OTHER CONVERSATIONS WITH {c.contact.name.split(' ')[0].toUpperCase()}</h3>
          {c.history.map((h) => (
            <button className="ib-hist" key={h.id} onClick={() => onOpen(h.id)}>
              <ChannelBadge channel={h.channel} label={h.channelLabel} size={20} />
              <span className="ib-grow">
                <b>{h.intentLabel}</b>
                <small>{h.preview}</small>
              </span>
              <small>{h.lastActivity}</small>
            </button>
          ))}
        </section>
      ) : null}

      {c.crmTimeline.length ? (
        <section className="card ib-box">
          <h3>RECENT CRM ACTIVITY</h3>
          {c.crmTimeline.map((a, i) => (
            <div className="ib-act" key={i}>
              {a.summary}
              <small>
                {a.author} · {a.ago}
              </small>
            </div>
          ))}
        </section>
      ) : null}
    </aside>
  )
}
