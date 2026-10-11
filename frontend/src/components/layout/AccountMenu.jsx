import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { useAuth } from '../../auth/context'
import { useMe } from '../../hooks/useMe'

// The person chip in the top bar: who you are, your role, and Sign out.
export default function AccountMenu() {
  const auth = useAuth()
  const me = useMe()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const box = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const away = (e) => !box.current?.contains(e.target) && setOpen(false)
    const esc = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', esc)
    }
  }, [open])

  async function signOut() {
    setOpen(false)
    await auth.signOut()
    navigate('/login')
  }

  const signInOn = auth.me?.authRequired

  return (
    <div className="account" ref={box}>
      <button className="top-profile" onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open} aria-label="Account menu">
        <div className="avatar">{me.initials}</div>
        <span className="top-profile-name">{me.name}</span>
        <span className="caret">
          <Icon name="down" size={13} />
        </span>
      </button>
      {open ? (
        <div className="account-menu" role="menu">
          <div className="account-who">
            <b>{me.name}</b>
            {me.email ? <span>{me.email}</span> : null}
            <span className="account-role">{me.role}{me.demo ? ' · demo account' : ''}</span>
          </div>
          {signInOn ? (
            <button role="menuitem" className="account-item" onClick={signOut}>
              <Icon name="arrow" size={14} /> Sign out
            </button>
          ) : (
            <p className="account-note">
              Sign-in is off, so everyone here acts as {me.name}. To use real accounts and roles, add your Supabase key and set <code>AUTH_REQUIRED=1</code> (see docs/access-control.md).
            </p>
          )}
        </div>
      ) : null}
    </div>
  )
}
