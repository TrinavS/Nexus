import { useEffect, useState } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { pages } from '../../data/navigation'
import { useAuth } from '../../auth/context'
import Sidebar from './Sidebar'
import Topbar from './Topbar'

export default function AppShell() {
  // On phones and tablets the sidebar slides in over the page; on a desktop it is always there.
  const [menuOpen, setMenuOpen] = useState(false)
  const auth = useAuth()
  const { pathname } = useLocation()
  const page = pages.find((p) => (p.path === '/' ? pathname === '/' : pathname === p.path || pathname.startsWith(p.path + '/')))
  const blocked = page?.permission && !auth.can(page.permission)

  useEffect(() => {
    if (!menuOpen) return undefined
    const esc = (e) => e.key === 'Escape' && setMenuOpen(false)
    const wide = window.matchMedia('(min-width: 1025px)')
    const close = () => wide.matches && setMenuOpen(false)
    document.addEventListener('keydown', esc)
    wide.addEventListener('change', close)
    document.body.classList.add('menu-open')       // stop the page behind from scrolling
    return () => {
      document.removeEventListener('keydown', esc)
      wide.removeEventListener('change', close)
      document.body.classList.remove('menu-open')
    }
  }, [menuOpen])

  return (
    <div className="app">
      <Sidebar open={menuOpen} onClose={() => setMenuOpen(false)} />
      {menuOpen ? <div className="sidebar-backdrop" onClick={() => setMenuOpen(false)} aria-hidden="true" /> : null}
      <main className="main">
        <Topbar onMenu={() => setMenuOpen(true)} menuOpen={menuOpen} />
        <div className="content">
          {blocked ? (
            <div className="card" style={{ padding: 28, maxWidth: 560 }} role="alert">
              <h2 style={{ margin: 0 }}>You don’t have access to {page.label}</h2>
              <p style={{ color: '#6b7385', lineHeight: 1.6 }}>
                Your role ({auth.me.role}) doesn’t include this area. If you need it, ask an admin to change your role.
              </p>
            </div>
          ) : (
            <Outlet />
          )}
        </div>
      </main>
    </div>
  )
}
