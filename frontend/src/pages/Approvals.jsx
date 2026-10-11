import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import { useAuth } from '../auth/context'
import LoadState from '../components/ui/LoadState'
import { useApi } from '../hooks/useApi'
import { useSettings } from '../hooks/useSettings'

function DecisionModal({ approval, decision, onClose, onConfirm, busy }) {
  const verb = decision === 'approve' ? 'Approve action' : 'Reject request'
  const [note, setNote] = useState('')

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        <span className="modal-icon">
          <Icon name="shield" />
        </span>
        <h2 id="modal-title">{verb}?</h2>
        <p>
          You are deciding on a sensitive action. It stays paused until someone decides.{' '}
          {decision === 'approve'
            ? 'Approving lets the task continue with its remaining steps.'
            : 'The agent will stop and the requester will be notified.'}
        </p>
        <div className="modal-review">
          <strong>{approval.agent}</strong>
          <br />
          {approval.desc.replace(/<[^>]*>/g, '')}
          <br />
          <span style={{ color: '#949aa7' }}>
            {approval.amount} · {approval.id}
          </span>
        </div>
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={300}
          placeholder="Add a note for the audit log (optional)"
          style={{ width: '100%', height: 54, margin: '10px 0 2px', padding: 8, fontSize: 10, border: '1px solid #e6e7ed', borderRadius: 8, resize: 'none' }}
        />
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Go back
          </button>
          <button className={'btn ' + (decision === 'approve' ? 'primary' : 'danger')} disabled={busy} onClick={() => onConfirm(note.trim())}>
            {verb}
          </button>
        </div>
      </section>
    </div>
  )
}

function ApprovalCard({ approval: a, expanded, onToggleReview, onDecision }) {
  const auth = useAuth()
  const canDecide = auth.can('approvals.decide')
  const own = auth.me?.authRequired && auth.me.roleKey !== 'owner' && a.person === auth.me.name
  const navigate = useNavigate()
  const links = a.campaignId ? (
    <button className="link-btn" onClick={() => navigate('/marketing/' + a.campaignId)}>
      View campaign
    </button>
  ) : a.taskId ? (
    <>
      <button className="link-btn" onClick={() => navigate('/command?task=' + a.taskId)}>
        View task
      </button>
      <button className="link-btn" onClick={() => navigate('/activity?task=' + a.taskId)}>
        Audit trail
      </button>
    </>
  ) : null
  if (a.status !== 'pending') {
    const verdict = a.status === 'approved' ? 'Approved' : 'Rejected'
    return (
      <article className="card approval-card">
        <div className="approval-head">
          <div className="approval-who">
            <span className="avatar purple">{a.initials}</span>
            <div>
              <h3>{a.agent} · {a.id}</h3>
              <p>
                Requested by {a.person} · {a.requested}
              </p>
            </div>
          </div>
          <Badge status={verdict} />
        </div>
        <div className="approval-description" dangerouslySetInnerHTML={{ __html: a.desc }} />
        <div style={{ fontSize: 10, color: '#687181' }}>
          {verdict} by {a.decidedBy} · {a.decidedAt}
          {a.note ? ' · “' + a.note + '”' : ''} · {a.amount}
          {a.planHash ? ` · plan v${a.planVersion} #${a.planHash.slice(0, 8)}` : ''}
        </div>
        <div style={{ display: 'flex', gap: 10, marginTop: 6 }}>{links}</div>
      </article>
    )
  }

  return (
    <article className="card approval-card">
      <div className="approval-head">
        <div className="approval-who">
          <span className="avatar purple">{a.initials}</span>
          <div>
            <h3>{a.agent} requests your approval</h3>
            <p>
              Requested by {a.person} · {a.id}
            </p>
          </div>
        </div>
        <span className="status pending">{a.risk} risk</span>
      </div>
      <div className="approval-description" dangerouslySetInnerHTML={{ __html: a.desc }} />
      <div className="approval-info">
        <div>
          <div className="info-label">AMOUNT</div>
          <div className="info-value">{a.amount}</div>
        </div>
        <div>
          <div className="info-label">REQUESTED</div>
          <div className="info-value">{a.requested}</div>
        </div>
        <div>
          <div className="info-label">RISK LEVEL</div>
          <div className="info-value risk">{a.risk}</div>
        </div>
        <div>
          <div className="info-label">AGENT</div>
          <div className="info-value">{a.agent}</div>
        </div>
        {a.planHash ? (
          <div>
            <div className="info-label">COVERS PLAN</div>
            <div className="info-value" title={a.planHash}>v{a.planVersion} · #{a.planHash.slice(0, 8)}</div>
          </div>
        ) : null}
      </div>
      {!a.planCurrent ? (
        <div className="approval-stale" role="alert">The plan changed after this was requested, so it can’t be approved any more. Open the task to review the new version.</div>
      ) : null}
      <div className="approval-actions">
        <span>
          <Icon name="shield" size={12} /> &nbsp;Action paused until a manager decides
        </span>
        <div style={{ display: 'flex', gap: 7, alignItems: 'center' }}>
          {links}
          <button className="btn small" onClick={() => onToggleReview(a.id)}>
            {expanded ? 'Hide details' : 'Review details'}
          </button>
          {canDecide && !own ? (
            <>
              <button className="btn danger small" onClick={() => onDecision(a.id, 'reject')}>
                Reject
              </button>
              <button className="btn success small" disabled={!a.planCurrent} onClick={() => onDecision(a.id, 'approve')}>
                Approve
              </button>
            </>
          ) : (
            <span className="crm-sub" title="Your role can't decide this request">{own ? 'Your own request: another approver decides' : 'Needs a manager'}</span>
          )}
        </div>
      </div>
      {expanded && (
        <div className="approval-expanded" style={{ marginTop: 11, borderTop: '1px solid #eff0f4', paddingTop: 11 }}>
          <div className="info-label">SUPPORTING INFORMATION</div>
          <div style={{ fontSize: 9, color: '#687181', lineHeight: 1.55, marginTop: 5, whiteSpace: 'pre-line' }}>{a.context}</div>
          <button className="link-btn" style={{ paddingLeft: 0, marginTop: 4 }}>
            View attached records <Icon name="arrow" size={10} />
          </button>
        </div>
      )}
    </article>
  )
}

export default function Approvals() {
  const toast = useToast()
  const [expanded, setExpanded] = useState({})
  const [decision, setDecision] = useState(null)
  const [tab, setTab] = useState('pending')
  const policy = useSettings()?.values
  const [busy, setBusy] = useState(false)
  const { data, loading, error } = useApi('/api/approvals/?status=' + tab)
  const approvalData = data?.approvals ?? []
  const counts = data?.counts ?? { pending: 0, approved: 0, rejected: 0 }

  const pending = approvalData.find((a) => a.id === decision?.id)

  async function confirmDecision(note) {
    if (!decision) return
    setBusy(true)
    try {
      await api(`/api/approvals/${decision.id}/${decision.decision}`, { method: 'POST', body: JSON.stringify({ note, planHash: pending?.planHash || undefined }) })
      toast((decision.decision === 'approve' ? 'Approved' : 'Rejected') + ' · ' + decision.id)
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy(false)
      setDecision(null)
      window.dispatchEvent(new Event('nexus:changed')) // refresh the list, tabs and sidebar badges
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="HUMAN IN THE LOOP"
        title="Approval center"
        desc="Sensitive actions always pause here. Review the context before authorizing an agent to proceed."
      >
        <button className="btn" onClick={() => setTab('approved')}>
          <Icon name="file" /> Approval history
        </button>
      </PageHeading>
      <div className="demo-banner">
        <Icon name="shield" />
        Manager authorization is required. No payment, message, or external action is approved automatically.
      </div>
      <div className="tabs">
        <button className={'tab' + (tab === 'pending' ? ' active' : '')} onClick={() => setTab('pending')}>
          Pending review <span className="count-pill">{counts.pending}</span>
        </button>
        <button className={'tab' + (tab === 'approved' ? ' active' : '')} onClick={() => setTab('approved')}>
          Approved
        </button>
        <button className={'tab' + (tab === 'rejected' ? ' active' : '')} onClick={() => setTab('rejected')}>
          Rejected
        </button>
      </div>
      <LoadState loading={loading} error={error}>
      <div className="approval-list">
        {approvalData.length === 0 ? (
          <div style={{ padding: 28, textAlign: 'center', color: '#9097a5', fontSize: 11 }}>
            {tab === 'pending'
              ? `Nothing is waiting for review. When an agent reaches a sensitive step (an email, a refund over ₹${policy ? policy.refund_review_threshold.toLocaleString() : '…'}, a discount over ${policy ? policy.discount_limit_pct : '…'}%) it pauses here.`
              : `No ${tab} requests yet.`}
          </div>
        ) : null}
        {approvalData.map((a) => (
          <ApprovalCard
            key={a.id}
            approval={a}
            expanded={!!expanded[a.id]}
            onToggleReview={(id) => setExpanded((prev) => ({ ...prev, [id]: !prev[id] }))}
            onDecision={(id, kind) => setDecision({ id, decision: kind })}
          />
        ))}
      </div>
      </LoadState>
      {decision && pending && (
        <DecisionModal
          approval={pending}
          decision={decision.decision}
          onClose={() => setDecision(null)}
          onConfirm={confirmDecision}
          busy={busy}
        />
      )}
    </>
  )
}
