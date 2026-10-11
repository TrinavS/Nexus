import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import PageHeading from '../components/ui/PageHeading'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

const SECTIONS = [
  ['workspace', 'Workspace'],
  ['approvals', 'Approval rules'],
  ['agents', 'Agent access'],
]

const NUMBER_FIELDS = [
  ['refund_review_threshold', 'Refunds above this need a manager', '₹', 'Refunds up to this amount run on their own.'],
  ['refund_high_risk_threshold', 'Refunds above this are marked high risk', '₹', 'Must be at least the review amount.'],
  ['discount_limit_pct', 'Discounts above this need a manager', '%', 'Applies to offers and to workflow replies.'],
  ['invoice_review_threshold', 'Invoices above this need a manager', '₹', 'Larger invoices are reviewed before they are issued.'],
]

export default function Settings() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const section = SECTIONS.some(([id]) => id === params.get('section')) ? params.get('section') : 'workspace'
  const { data, loading, error } = useApi('/api/settings')
  const [edits, setEdits] = useState({})
  const [busy, setBusy] = useState(false)

  const values = data ? { ...data.values, ...edits } : null
  const dirty = Object.keys(edits).length > 0

  async function save() {
    setBusy(true)
    try {
      const body = Object.fromEntries(Object.entries(edits).map(([k, v]) => [k, typeof v === 'string' && k !== 'workspace_name' ? Number(v) : v]))
      await api('/api/settings', { method: 'PUT', body: JSON.stringify(body) })
      setEdits({})
      window.dispatchEvent(new Event('nexus:changed'))
      toast('Settings saved. New limits apply to the next task.')
    } catch (e) {
      toast(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="WORKSPACE ADMIN"
        title="Settings"
        desc="The workspace name and the guardrails Nexus applies to its agents. Changes take effect immediately and are recorded in the audit log."
      >
        {dirty ? (
          <button className="btn" disabled={busy} onClick={() => setEdits({})}>
            <Icon name="undo" /> Discard
          </button>
        ) : null}
        <button className="btn primary" disabled={!dirty || busy} onClick={save}>
          <Icon name="check" /> Save changes
        </button>
      </PageHeading>

      <LoadState loading={loading || !data} error={error}>
        {values ? (
          <div className="settings-grid">
            <nav className="card settings-menu" aria-label="Settings sections">
              {SECTIONS.map(([id, label]) => (
                <button key={id} className={section === id ? 'active' : ''} onClick={() => setParams({ section: id })}>
                  {label}
                </button>
              ))}
            </nav>

            <section className="card settings-panel">
              {section === 'workspace' ? (
                <>
                  <h2>Workspace</h2>
                  <p>How this workspace is named across Nexus.</p>
                  <div className="config-field">
                    <label htmlFor="ws-name">WORKSPACE NAME</label>
                    <input id="ws-name" value={values.workspace_name} maxLength={60} onChange={(e) => setEdits({ ...edits, workspace_name: e.target.value })} />
                  </div>
                  <div className="config-field">
                    <label htmlFor="ws-mins">TIME SAVED PER COMPLETED TASK (MINUTES)</label>
                    <input id="ws-mins" type="number" min={data.limits.minutes_saved_per_task.min} max={data.limits.minutes_saved_per_task.max} value={values.minutes_saved_per_task} onChange={(e) => setEdits({ ...edits, minutes_saved_per_task: e.target.value })} />
                    <div className="config-help">An estimate used for the “Time saved” tile on the Overview. It is labelled as an estimate there.</div>
                  </div>
                  <div className="notice" style={{ marginTop: 18 }}>
                    <Icon name="shield" size={12} /> &nbsp;Members, roles and sign-in come with accounts. Until then everyone acts as <b>{data.user}</b>.
                  </div>
                </>
              ) : null}

              {section === 'approvals' ? (
                <>
                  <h2>Approval rules</h2>
                  <p>When a task goes over these numbers, it pauses on the Approvals page until a manager decides.</p>
                  {NUMBER_FIELDS.map(([key, label, unit, help]) => (
                    <div className="config-field" key={key}>
                      <label htmlFor={key}>{label.toUpperCase()}</label>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, maxWidth: 260 }}>
                        <span style={{ color: '#7c8497', fontSize: 11, minWidth: 10 }}>{unit === '₹' ? '₹' : ''}</span>
                        <input id={key} type="number" min={data.limits[key].min} max={data.limits[key].max} value={values[key]} onChange={(e) => setEdits({ ...edits, [key]: e.target.value })} />
                        <span style={{ color: '#7c8497', fontSize: 11 }}>{unit === '%' ? '%' : ''}</span>
                      </div>
                      <div className="config-help">{help}</div>
                    </div>
                  ))}
                  <div className="config-field">
                    <label>ALWAYS REVIEWED, WHATEVER THE NUMBERS SAY</label>
                    <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 11, color: '#4b5363', lineHeight: 1.8 }}>
                      {data.alwaysReviewed.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  </div>
                </>
              ) : null}

              {section === 'agents' ? (
                <>
                  <h2>Agent access</h2>
                  <p>What each agent is allowed to do. An agent can only use the tools listed here, and anything else it plans is removed before it runs.</p>
                  {data.agentAccess.map((a) => (
                    <div className="setting-row" key={a.agent} style={{ alignItems: 'flex-start' }}>
                      <div>
                        <strong>{a.agent}</strong>
                        <span>{a.tools.length ? a.tools.map((t) => t.description).join(' · ') : 'Chat only: greetings and questions answered from the Knowledge Base.'}</span>
                      </div>
                    </div>
                  ))}
                  <div className="config-help" style={{ marginTop: 12 }}>
                    Connectors these tools rely on can be switched off on the Integrations page.
                  </div>
                </>
              ) : null}
            </section>
          </div>
        ) : null}
      </LoadState>
    </>
  )
}
