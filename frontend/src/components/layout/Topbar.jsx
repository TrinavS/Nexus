import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { pages } from '../../data/navigation'
import { api } from '../../api'
import { useToast } from '../../context/toast'
import { useApi } from '../../hooks/useApi'
import { useMe } from '../../hooks/useMe'
import { useSettings } from '../../hooks/useSettings'

function Bell({ pending, teamPending }) {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const { data } = useApi('/api/notifications/', { until: () => false, intervalMs: 5000 })
  const items = data?.notifications ?? []
  const unread = data?.unread ?? 0
  const badge = unread + pending + teamPending

  useEffect(() => {
    if (!open) return
    const away = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false)
    const esc = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', esc)
    }
  }, [open])

  const changed = () => window.dispatchEvent(new Event('nexus:changed'))
  async function go(n) {
    setOpen(false)
    try {
      await api(`/api/notifications/${n.id}/read`, { method: 'POST' })
      changed()
    } catch {
      /* the link still works */
    }
    if (n.link) navigate(n.link)
  }
  async function readAll() {
    try {
      await api('/api/notifications/read-all', { method: 'POST' })
      changed()
    } catch {
      /* ignore */
    }
  }

  return (
    <div className="bell-wrap" ref={ref}>
      <button className="icon-btn" onClick={() => setOpen((o) => !o)} aria-label={`Notifications${badge ? `, ${badge} new` : ''}`} aria-expanded={open}>
        <Icon name="bell" />
        {badge ? <i className="notification-dot" /> : null}
      </button>
      {open ? (
        <div className="bell-menu" role="menu">
          <div className="bell-head">
            <b>Notifications</b>
            {unread ? (
              <button className="link-btn" onClick={readAll}>
                Mark all read
              </button>
            ) : null}
          </div>
          {pending ? (
            <button className="bell-item" role="menuitem" onClick={() => (setOpen(false), navigate('/approvals'))}>
              <i className="bell-lvl warning" />
              <span>
                <b>{pending} approval{pending === 1 ? '' : 's'} waiting</b>
                <small>Review and decide</small>
              </span>
            </button>
          ) : null}
          {teamPending ? (
            <button className="bell-item" role="menuitem" onClick={() => (setOpen(false), navigate('/team?view=approvals'))}>
              <i className="bell-lvl warning" />
              <span>
                <b>{teamPending} team task approval{teamPending === 1 ? '' : 's'} waiting</b>
                <small>Review the team approval queue</small>
              </span>
            </button>
          ) : null}
          {items.length === 0 && !pending && !teamPending ? <div className="bell-empty">You’re all caught up.</div> : null}
          {items.map((n) => (
            <button key={n.id} className={'bell-item' + (n.read ? ' read' : '')} role="menuitem" onClick={() => go(n)}>
              <i className={'bell-lvl ' + n.level} />
              <span>
                <b>{n.title}</b>
                {n.body ? <small className="body">{n.body}</small> : null}
                <small>{n.ago}</small>
              </span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

export default function Topbar({ onMenu = () => {}, menuOpen = false }) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const toast = useToast()
  const me = useMe()
  const workspace = useSettings()?.values.workspace_name ?? 'Workspace'
  const { data: stats } = useApi('/api/dashboard/stats', { until: () => false, intervalMs: 5000 })
  const pending = stats?.pendingApprovals ?? 0
  const teamPending = stats?.pendingTeamApprovals ?? 0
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
      <button className="icon-btn menu-btn" onClick={onMenu} aria-label="Open the menu" aria-expanded={menuOpen} aria-controls="app-sidebar">
        <Icon name="menu" />
      </button>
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
        <Bell pending={pending} teamPending={teamPending} />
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
