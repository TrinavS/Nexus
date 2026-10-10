import { useState } from 'react'
import Icon from '../icons/Icon'
import PageHeading from '../components/ui/PageHeading'
import DemoBanner from '../components/ui/DemoBanner'
import { useToast } from '../context/toast'

const menu = ['Workspace', 'Members & roles', 'Agent permissions', 'Notifications', 'Security & data']

const rows = [
  ['Require review for sensitive actions', 'Agents pause before payments, refunds, and external messages.'],
  ['Notify managers about pending approvals', 'Show a notification when a request needs attention.'],
  ['Write all agent steps to audit log', 'Maintain a traceable record of agent activity.'],
]

export default function Settings() {
  const toast = useToast()
  const [active, setActive] = useState('Workspace')
  const [toggles, setToggles] = useState([true, true, true])

  return (
    <>
      <PageHeading
        eyebrow="WORKSPACE ADMIN"
        title="Settings"
        desc="Manage workspace details, notifications, and the guardrails applied to AI agents."
      >
        <button className="btn primary" onClick={() => toast('Settings saved · Demo only')}>
          <Icon name="check" /> Save changes
        </button>
      </PageHeading>
      <DemoBanner />
      <div className="settings-grid">
        <nav className="card settings-menu">
          {menu.map((m) => (
            <button key={m} className={active === m ? 'active' : ''} onClick={() => setActive(m)}>
              {m}
            </button>
          ))}
        </nav>
        <section className="card settings-panel">
          <h2>Workspace preferences</h2>
          <p>Configure how Nexus behaves across this demo workspace.</p>
          <div className="config-field">
            <label>WORKSPACE NAME</label>
            <input defaultValue="Northstar Studio" />
          </div>
          <div className="config-field">
            <label>TIME ZONE</label>
            <select>
              <option>Asia/Kolkata (UTC+05:30)</option>
              <option>America/Los_Angeles</option>
            </select>
          </div>
          {rows.map((r, i) => (
            <div className="setting-row" key={r[0]}>
              <div>
                <strong>{r[0]}</strong>
                <span>{r[1]}</span>
              </div>
              <button
                className={'toggle' + (toggles[i] ? ' on' : '')}
                aria-label={r[0]}
                onClick={() => setToggles((prev) => prev.map((v, idx) => (idx === i ? !v : v)))}
              />
            </div>
          ))}
        </section>
      </div>
    </>
  )
}
