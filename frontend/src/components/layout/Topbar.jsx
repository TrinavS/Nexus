import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { pages } from '../../data/navigation'
import { useToast } from '../../context/toast'

export default function Topbar() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const toast = useToast()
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
        <span>Workspace</span>
        <Icon name="down" size={12} />
        <strong>{current.label}</strong>
      </div>
      <div className="top-actions">
        <label className="global-search">
          <Icon name="search" size={15} />
          <input
            ref={searchRef}
            id="global-search"
            placeholder="Search anything…"
            aria-label="Global search"
            onChange={(e) => {
              const q = e.target.value
              if (q.length > 1 && pathname === '/') toast('Search across tasks, agents, and logs · "' + q + '"')
            }}
          />
          <span style={{ fontSize: 8, color: '#a8adba' }}>⌘ K</span>
        </label>
        <button className="icon-btn" onClick={() => toast('You’re all caught up.')} aria-label="Notifications">
          <Icon name="bell" />
          <i className="notification-dot" />
        </button>
        <button className="icon-btn" onClick={() => toast('Help center · Demo workspace')} aria-label="Help">
          <Icon name="help" />
        </button>
        <span className="top-divider" />
        <button className="top-profile" onClick={() => navigate('/login')} aria-label="Sign out to demo login">
          <div className="avatar">SC</div>
          <span className="top-profile-name">Sarah Chen</span>
          <span className="caret">
            <Icon name="down" size={13} />
          </span>
        </button>
      </div>
    </header>
  )
}
