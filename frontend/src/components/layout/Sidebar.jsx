import { Fragment } from 'react'
import { NavLink } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { pages } from '../../data/navigation'
import { useApi } from '../../hooks/useApi'
import { useMe } from '../../hooks/useMe'

export default function Sidebar() {
  const me = useMe()
  // Badge counts: refresh every 5s, and immediately after any `nexus:changed` event.
  const { data: stats } = useApi('/api/dashboard/stats', { until: () => false, intervalMs: 5000 })
  const counts = { tasks: stats?.openTasks, approvals: stats?.pendingApprovals }
  const items = pages.map((p, i) => ({
    page: p,
    showGroup: Boolean(p.group) && p.group !== (pages[i - 1]?.group || ''),
  }))

  return (
    <aside className="sidebar">
      <NavLink className="brand" to="/">
        <span className="brand-mark">
          <Icon name="nexus" size={21} />
        </span>
        <span className="brand-name-wrap">
          <span className="brand-name">NEXUS</span>
          <span className="brand-sub">AI BUSINESS PLATFORM</span>
        </span>
      </NavLink>
      <nav className="nav" aria-label="Main navigation">
        {items.map(({ page: p, showGroup }) => (
          <Fragment key={p.id}>
            {showGroup && <div className="nav-label">{p.group}</div>}
            <NavLink
              to={p.path}
              end={p.path === '/'}
              title={p.label}
              className={({ isActive }) => 'nav-item' + (isActive ? ' active' : '')}
            >
              <Icon name={p.icon} />
              <span>{p.label}</span>
              {counts[p.id] > 0 && <span className="nav-count">{counts[p.id]}</span>}
            </NavLink>
          </Fragment>
        ))}
      </nav>
      <div className="sidebar-bottom">
        <div className="side-note">
          <div className="side-note-title">Your AI workspace</div>
          <div className="side-note-copy">Agents are working safely inside your business guardrails.</div>
        </div>
        <div className="workspace-user">
          <div className="avatar">{me.initials}</div>
          <div className="user-info">
            <div className="user-name">{me.name}</div>
            <div className="user-role">{me.role}</div>
          </div>
          <span className="side-more">
            <Icon name="more" />
          </span>
        </div>
      </div>
    </aside>
  )
}
