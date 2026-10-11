import { Fragment } from 'react'
import { NavLink } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { pages } from '../../data/navigation'
import { useApi } from '../../hooks/useApi'
import { useMe } from '../../hooks/useMe'
import { useAuth } from '../../auth/context'

export default function Sidebar({ open = false, onClose = () => {} }) {
  const me = useMe()
  const auth = useAuth()
  const { data: bill } = useApi('/api/billing', { until: () => false, intervalMs: 5000 })
  const tasks = bill?.usage.tasks
  // Badge counts: refresh every 5s, and immediately after any `nexus:changed` event.
  const { data: stats } = useApi('/api/dashboard/stats', { until: () => false, intervalMs: 5000 })
  const counts = { tasks: stats?.openTasks, team: stats?.pendingTeamApprovals, approvals: stats?.pendingApprovals, inbox: stats?.unreadConversations }
  const visible = pages.filter((p) => !p.permission || auth.can(p.permission))
  const items = visible.map((p, i) => ({
    page: p,
    showGroup: Boolean(p.group) && p.group !== (visible[i - 1]?.group || ''),
  }))

  return (
    <aside className={'sidebar' + (open ? ' open' : '')} id="app-sidebar" aria-label="Sidebar">
      <button className="sidebar-close" onClick={onClose} aria-label="Close the menu">
        <Icon name="close" size={16} />
      </button>
      <NavLink className="brand" to="/" onClick={onClose}>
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
              onClick={onClose}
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
          <div className="side-note-title">{bill ? `${bill.plan[0].toUpperCase()}${bill.plan.slice(1)} plan${bill.status === 'trialing' ? ' · trial' : bill.status === 'past_due' ? ' · payment due' : ''}` : 'Your AI workspace'}</div>
          <div className="side-note-copy">
            {tasks ? `${tasks.used.toLocaleString()}${tasks.limit == null ? '' : ' of ' + tasks.limit.toLocaleString()} tasks used this period.` : 'Agents are working safely inside your business guardrails.'}{' '}
            <NavLink to="/billing" onClick={onClose} style={{ color: '#b9adff', fontWeight: 700 }}>Billing →</NavLink>
          </div>
        </div>
        <div className="workspace-user">
          <div className="avatar">{me.initials}</div>
          <div className="user-info">
            <div className="user-name">{me.name}</div>
            <div className="user-role">{me.role}</div>
          </div>
          {auth.me?.authRequired ? (
            <button className="side-more" onClick={auth.signOut} title="Sign out" aria-label="Sign out">
              <Icon name="arrow" />
            </button>
          ) : (
            <span className="side-more">
              <Icon name="more" />
            </span>
          )}
        </div>
      </div>
    </aside>
  )
}
