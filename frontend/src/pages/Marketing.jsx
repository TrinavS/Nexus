import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import Badge from '../components/ui/Badge'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import NewCampaignModal from '../components/marketing/NewCampaignModal'
import { STATUS_LABEL, pct } from '../components/marketing/marketingFormat'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const refresh = () => window.dispatchEvent(new Event('nexus:changed'))

export default function Marketing() {
  const navigate = useNavigate()
  const toast = useToast()
  const { data, loading, error } = useApi('/api/marketing/campaigns', { until: () => false, intervalMs: 5000 })
  const { data: summary } = useApi('/api/marketing/summary', { until: () => false, intervalMs: 5000 })
  const [creating, setCreating] = useState(false)
  const campaigns = data?.campaigns ?? []
  const running = campaigns.some((c) => c.status === 'running')

  async function advance(days) {
    try {
      const r = await api('/api/marketing/simulate/advance', { method: 'POST', body: JSON.stringify({ days }) })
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
        title="Marketing automation"
        desc="Send an email, or a timed sequence, to a group of contacts from your CRM. Nexus drafts the emails, a manager approves the launch, and every send lands on the contact’s timeline."
      >
        <button className="btn primary" onClick={() => setCreating(true)}>
          <Icon name="plus" /> New campaign
        </button>
      </PageHeading>

      <div className="metrics">
        <Metric label="Campaigns" value={summary ? String(summary.campaigns) : '—'} note={summary ? `${summary.running} running · ${summary.pendingApproval} awaiting approval` : ''} icon="mail" />
        <Metric
          label="Emails sent"
          value={summary ? summary.emailsSentPeriod.toLocaleString() : '—'}
          note={summary ? (summary.emailLimit == null ? 'this period · unlimited' : `of ${summary.emailLimit.toLocaleString()} this period`) : ''}
          icon="send"
          to="/billing"
        />
        <Metric label="Open rate" value={summary ? pct(summary.openRate) : '—'} note="simulated in this workspace" icon="eye" />
        <Metric label="Unsubscribed" value={summary ? String(summary.optedOut) : '—'} note="contacts who opted out" icon="users" to="/crm" />
      </div>

      <div className="mk-banner blue">
        <span>
          <b>Sending is simulated.</b> Emails are recorded and logged in the CRM, but nothing leaves this workspace. Opens, clicks and unsubscribes are generated for demonstration and
          are labelled as simulated.
        </span>
      </div>

      <LoadState loading={loading} error={error}>
        <section className="card" style={{ padding: 16 }}>
          {campaigns.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '34px 12px', color: '#7b8392', fontSize: 11, lineHeight: 1.7 }}>
              <b style={{ fontSize: 13, color: 'var(--ink)' }}>No campaigns yet</b>
              <br />
              Create one, or ask the Sales Agent in the Command Center: “Draft a campaign to re-engage our qualified leads”.
              <br />
              <button className="btn primary small" style={{ marginTop: 12 }} onClick={() => setCreating(true)}>
                <Icon name="plus" /> New campaign
              </button>
            </div>
          ) : (
            <>
              <div className="mk-row head">
                <span>CAMPAIGN</span>
                <span>STATUS</span>
                <span className="hide-sm">RECIPIENTS</span>
                <span className="hide-sm">SENT</span>
                <span className="hide-sm">OPENED</span>
                <span className="hide-sm">CREATED</span>
              </div>
              {campaigns.map((c) => (
                <div className="mk-row" key={c.id} role="link" tabIndex={0} onClick={() => navigate('/marketing/' + c.id)} onKeyDown={(e) => e.key === 'Enter' && navigate('/marketing/' + c.id)}>
                  <span>
                    <div className="mk-name">{c.name}</div>
                    <div className="mk-sub">
                      {c.steps.length} email{c.steps.length === 1 ? '' : 's'} · {c.goal || 'No goal set'}
                    </div>
                  </span>
                  <Badge status={STATUS_LABEL[c.status]} />
                  <span className="mk-num hide-sm">{c.recipients ?? '—'}</span>
                  <span className="mk-num hide-sm">{c.stats.sent}</span>
                  <span className="mk-num hide-sm">{pct(c.stats.openRate)}</span>
                  <span className="mk-sub hide-sm" style={{ marginTop: 0 }}>{c.created.split(',')[0]}</span>
                </div>
              ))}
            </>
          )}
        </section>

        {running ? (
          <section className="card mk-clock">
            <div>
              <b style={{ fontSize: 11 }}>Test clock</b>
              <p>Follow-up emails go out after their waiting period, and there’s no real calendar to wait on. Jump ahead to see the next emails in your running sequences.</p>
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
        <NewCampaignModal
          onClose={() => setCreating(false)}
          onCreated={(c) => {
            setCreating(false)
            refresh()
            navigate('/marketing/' + c.id)
          }}
        />
      ) : null}
    </>
  )
}
