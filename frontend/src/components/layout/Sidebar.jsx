import { Fragment } from 'react'
import { NavLink } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { pages } from '../../data/navigation'

export default function Sidebar() {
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
              {p.count && <span className="nav-count">{p.count}</span>}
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
          <div className="avatar">SC</div>
          <div className="user-info">
            <div className="user-name">Sarah Chen</div>
            <div className="user-role">Workspace admin</div>
          </div>
          <span className="side-more">
            <Icon name="more" />
          </span>
        </div>
      </div>
    </aside>
  )
}
