import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { pages } from '../../data/navigation'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { useMe } from '../../hooks/useMe'
import { useSettings } from '../../hooks/useSettings'

export default function Topbar() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const toast = useToast()
  const me = useMe()
  const workspace = useSettings()?.values.workspace_name ?? 'Workspace'
  const { data: stats } = useApi('/api/dashboard/stats', { until: () => false, intervalMs: 5000 })
  const pending = stats?.pendingApprovals ?? 0
  const searchRef = useRef(null)
  const current = pages.find((p) => p.path === pathname) || pages[0]

  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        searchRef.current?.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  return (
    <header className="topbar">
      <div className="crumb">
        <span>{workspace}</span>
        <Icon name="down" size={12} />
        <strong>{current.label}</strong>
      </div>
      <div className="top-actions">
        <label className="global-search">
          <Icon name="search" size={15} />
          <input
            ref={searchRef}
            id="global-search"
            placeholder="Search tasks, agents, people…"
            aria-label="Global search"
            onKeyDown={(e) => {
              const q = e.currentTarget.value.trim()
              if (e.key === 'Enter' && q) {
                navigate('/tasks?q=' + encodeURIComponent(q))
                e.currentTarget.blur()
              }
            }}
          />
          <span style={{ fontSize: 8, color: '#a8adba' }}>⌘ K</span>
        </label>
        <button
          className="icon-btn"
          onClick={() => (pending ? navigate('/approvals') : toast('You’re all caught up. Nothing is waiting for approval.'))}
          aria-label="Notifications"
        >
          <Icon name="bell" />
          {pending ? <i className="notification-dot" /> : null}
        </button>
        <button
          className="icon-btn"
          onClick={() => toast('Start on the Dashboard: describe a task, approve anything that pauses, and check Activity Logs.')}
          aria-label="Help"
        >
          <Icon name="help" />
        </button>
        <span className="top-divider" />
        <button className="top-profile" onClick={() => navigate('/login')} aria-label="Sign out to demo login">
          <div className="avatar">{me.initials}</div>
          <span className="top-profile-name">{me.name}</span>
          <span className="caret">
            <Icon name="down" size={13} />
          </span>
        </button>
      </div>
    </header>
  )
}
