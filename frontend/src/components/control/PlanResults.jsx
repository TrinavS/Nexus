import { useEffect, useState } from 'react'
import Icon from '../../icons/Icon'
import { useApi } from '../../hooks/useApi'

const GROUPS = [
  ['completed', 'Completed and verified', '✓', 'ok'],
  ['successful', 'Completed', '✓', 'ok'],
  ['unverified', 'Unverified · needs review', '?', 'warn'],
  ['failed', 'Failed', '✗', 'bad'],
  ['incomplete', 'Incomplete', '…', 'warn'],
]
const VERIFY = { verified: 'Verified', unverified: 'Not verified', failed: 'Verification failed', not_applicable: 'Nothing to verify' }

// Verified outcomes stay distinct from uncertain, failed, and unfinished actions.
export function PlanResults({ plan, onTrace }) {
  const r = plan?.report
  if (!r) return null
  const results = { ...r, successful: r.successful || [], incomplete: r.incomplete || [] }
  if (results.completed.length + results.successful.length + results.unverified.length + results.failed.length + results.incomplete.length === 0) return null
  return (
    <section className="pr-results" aria-label="Results">
      <div className="pr-res-head">
        <h3>RESULTS</h3>
        <button className="link-btn" onClick={onTrace}>
          How did this happen? <Icon name="arrow" size={10} />
        </button>
      </div>
      {GROUPS.map(([key, label, icon, tone]) =>
        results[key].length ? (
          <div className={'pr-res ' + tone} key={key}>
            <b>{icon} {label} ({results[key].length})</b>
            {results[key].map((x) => (
              <div key={x.actionId || x.step}>
                <span>{x.title}</span>
                <small>{key === 'completed' ? `${x.result || ''}${x.detail ? `${x.result ? ' · ' : ''}${x.detail}` : ''}` : key === 'successful' ? x.result || x.detail : x.detail || x.result || 'Execution has not reached a verified result.'}{key === 'unverified' && x.result ? ` (${x.result})` : ''}</small>
              </div>
            ))}
          </div>
        ) : null,
      )}
    </section>
  )
}

const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '')

export function TraceDrawer({ taskId, onClose }) {
  const { data: t, error } = useApi(`/api/tasks/${taskId}/trace`)
  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])
  const [open, setOpen] = useState(null)

  return (
    <>
      <div className="crm-backdrop" onClick={onClose} />
      <aside className="crm-panel au-drawer" role="dialog" aria-modal="true" aria-label="Action trace">
        <div className="crm-panel-head">
          <div className="au-grow">
            <h2>Trace · {taskId}</h2>
            <div className="crm-sub" style={{ marginTop: 4 }}>From the request, to the plan, to the approval, to what ran.</div>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <Icon name="close" />
          </button>
        </div>
        <div className="crm-panel-body">
          {error ? <div style={{ color: '#b42318' }}>Couldn’t load the trace: {error}</div> : null}
          {!t && !error ? <div style={{ color: '#9097a5' }}>Loading…</div> : null}
          {t ? (
            <>
              <section>
                <h3>REQUEST</h3>
                <p className="tr-req">“{t.request}”</p>
              </section>
              <section>
                <h3>PLAN VERSIONS</h3>
                {t.plans.map((p) => (
                  <div className={'tr-row' + (p.current ? ' on' : '')} key={p.version}>
                    <button className="tr-main" onClick={() => setOpen(open === p.version ? null : p.version)}>
                      <b>v{p.version} · #{p.hash.slice(0, 8)}</b>
                      <small>{p.reason === 'planned' ? 'Planned by the agent' : `Edited by ${p.by}`} · {when(p.at)}</small>
                    </button>
                    {p.current ? <span className="tr-cur">current</span> : <span className="tr-old">replaced</span>}
                    {open === p.version ? <pre className="wf-code">{p.steps.map((s, i) => `${i + 1}. ${s.name || s.tool}  ${JSON.stringify(s.args)}`).join('\n')}</pre> : null}
                  </div>
                ))}
              </section>
              <section>
                <h3>APPROVALS</h3>
                {t.approvals.length === 0 ? <div className="crm-sub">No approval was needed or requested.</div> : null}
                {t.approvals.map((a) => (
                  <div className="tr-row" key={a.id}>
                    <div className="tr-main">
                      <b>{a.id} · {a.status}</b>
                      <small>
                        for plan v{a.planVersion} #{(a.planHash || '').slice(0, 8)} · step {a.step != null ? a.step + 1 : '?'} · {a.risk} risk
                        {a.decidedBy ? ` · ${a.decidedBy}` : ''}{a.note ? ` · “${a.note}”` : ''}
                      </small>
                    </div>
                  </div>
                ))}
              </section>
              <section>
                <h3>WHAT RAN</h3>
                {t.executions.length === 0 ? <div className="crm-sub">Nothing has run.</div> : null}
                {t.executions.map((x) => (
                  <div className="tr-row" key={x.id}>
                    <div className="tr-main">
                      <b>{x.title}</b>
                      <small>
                        {x.status} · {VERIFY[x.verification]} · plan v{x.planVersion} #{x.planHash.slice(0, 8)}
                        {x.approvalId ? ` · approved as ${x.approvalId}` : ''} · by {x.executedBy} · {when(x.finishedAt)}
                      </small>
                      {x.verificationDetail ? <small>{x.verificationDetail}</small> : null}
                    </div>
                  </div>
                ))}
              </section>
            </>
          ) : null}
        </div>
      </aside>
    </>
  )
}
