import { useApi } from '../../hooks/useApi'
import StageTag from './StageTag'

// Open leads that need a follow-up, most neglected first. Reading this list changes nothing: the suggestion is only
// stored (and still only a suggestion) once someone opens the lead.
export default function FollowUpQueue({ onOpen }) {
  const { data } = useApi('/api/nba/queue')
  const leads = data?.leads ?? []
  if (!leads.length) return null
  return (
    <section className="card nba-queue" aria-label="Leads that need a follow-up">
      <div className="section-heading" style={{ marginBottom: 6 }}>
        <div>
          <h2>Needs follow-up</h2>
          <p>Open leads that have gone quiet, most overdue first. Open one to see why and to review a suggested next step. Nothing happens until you approve it.</p>
        </div>
      </div>
      {leads.slice(0, 6).map((l) => (
        <button className="nba-queue-row" key={l.contactId} onClick={() => onOpen(l.contactId)}>
          <StageTag stage={l.stage} />
          <span>
            <span className="crm-name">
              {l.name} · {l.company}
            </span>
            <span className="crm-sub" style={{ display: 'block' }}>{l.reason}</span>
          </span>
          <span className="nba-tag">{l.actionLabel}</span>
        </button>
      ))}
      {leads.length > 6 ? <div className="crm-sub" style={{ paddingTop: 8 }}>and {leads.length - 6} more</div> : null}
    </section>
  )
}
