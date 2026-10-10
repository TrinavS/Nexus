import { useEffect, useState } from 'react'
import Icon from '../icons/Icon'
import Badge from '../components/ui/Badge'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import LoadState from '../components/ui/LoadState'
import { useApi } from '../hooks/useApi'

function DecisionModal({ approval, decision, onClose, onConfirm }) {
  const verb = decision === 'approve' ? 'Approve action' : 'Reject request'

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
          You are deciding on a sensitive action. This demo requires an explicit manager decision.{' '}
          {decision === 'approve'
            ? 'Approval will authorize the agent to proceed in the illustrative workflow.'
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
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>
            Go back
          </button>
          <button className={'btn ' + (decision === 'approve' ? 'primary' : 'danger')} onClick={onConfirm}>
            {verb}
          </button>
        </div>
      </section>
    </div>
  )
}

function ApprovalCard({ approval: a, expanded, onToggleReview, onDecision, decided }) {
  if (decided) {
    return (
      <article className="card approval-card" style={{ opacity: 0.55 }}>
        <div style={{ padding: 12, fontSize: 11, color: '#536071' }}>
          <Badge status={decided} /> &nbsp; {a.id} · {decided} by Sarah Chen just now. Demo decision recorded.
        </div>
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
      </div>
      <div className="approval-actions">
        <span>
          <Icon name="shield" size={12} /> &nbsp;Action paused until a manager decides
        </span>
        <div style={{ display: 'flex', gap: 7 }}>
          <button className="btn small" onClick={() => onToggleReview(a.id)}>
            {expanded ? 'Hide details' : 'Review details'}
          </button>
          <button className="btn danger small" onClick={() => onDecision(a.id, 'reject')}>
            Reject
          </button>
          <button className="btn success small" onClick={() => onDecision(a.id, 'approve')}>
            Approve
          </button>
        </div>
      </div>
      {expanded && (
        <div className="approval-expanded" style={{ marginTop: 11, borderTop: '1px solid #eff0f4', paddingTop: 11 }}>
          <div className="info-label">SUPPORTING INFORMATION</div>
          <div style={{ fontSize: 9, color: '#687181', lineHeight: 1.55, marginTop: 5 }}>{a.context}</div>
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
  const [decided, setDecided] = useState({})
  const { data, loading, error } = useApi('/api/approvals/?status=pending')
  const approvalData = data?.approvals ?? []

  const pending = approvalData.find((a) => a.id === decision?.id)

  function confirmDecision() {
    if (decision) {
      const label = decision.decision === 'approve' ? 'Approved' : 'Rejected'
      setDecided((prev) => ({ ...prev, [decision.id]: label }))
      toast(label + ' · Demo decision recorded.')
      setDecision(null)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="HUMAN IN THE LOOP"
        title="Approval center"
        desc="Sensitive actions always pause here. Review the context before authorizing an agent to proceed."
      >
        <button className="btn">
          <Icon name="file" /> Approval history
        </button>
      </PageHeading>
      <div className="demo-banner">
        <Icon name="shield" />
        Manager authorization is required. No payment, message, or external action is approved automatically.
      </div>
      <div className="tabs">
        <button className="tab active">
          Pending review <span className="count-pill">{approvalData.length}</span>
        </button>
        <button className="tab" onClick={() => toast('Approved requests · Demo only')}>
          Approved
        </button>
        <button className="tab" onClick={() => toast('Rejected requests · Demo only')}>
          Rejected
        </button>
      </div>
      <LoadState loading={loading} error={error}>
      <div className="approval-list">
        {approvalData.map((a) => (
          <ApprovalCard
            key={a.id}
            approval={a}
            expanded={!!expanded[a.id]}
            decided={decided[a.id]}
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
        />
      )}
    </>
  )
}
