import { useEffect, useState } from 'react'
import { Outlet } from 'react-router-dom'
import Sidebar from './Sidebar'
import Topbar from './Topbar'

export default function AppShell() {
  // On phones and tablets the sidebar slides in over the page; on a desktop it is always there.
  const [menuOpen, setMenuOpen] = useState(false)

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
          <Outlet />
        </div>
      </main>
    </div>
  )
}
