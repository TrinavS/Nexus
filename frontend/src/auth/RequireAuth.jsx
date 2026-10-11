import { Navigate } from 'react-router-dom'
import { useAuth } from './context'

function Screen({ title, children }) {
  return (
    <div className="login-page">
      <section className="login-left">
        <div className="login-form-wrap">
          <h1>{title}</h1>
          {children}
        </div>
      </section>
    </div>
  )
}

// Everything inside needs a signed-in person who has been given access.
export default function RequireAuth({ children }) {
  const auth = useAuth()
  if (auth.status === 'loading') return <Screen title="Loading…" />
  if (auth.status === 'signedOut' || auth.status === 'unconfigured') return <Navigate to="/login" replace />
  if (auth.status === 'error')
    return (
      <Screen title="Can’t reach Nexus">
        <p>{auth.error}</p>
        <button className="btn primary" onClick={auth.refresh}>Try again</button>
      </Screen>
    )
  if (auth.status === 'pending')
    return (
      <Screen title="Waiting for access">
        <p>You’re signed in as <b>{auth.me.email || auth.me.name}</b>, but an admin hasn’t given you a role yet. Ask them to open Team → People and choose one for you, then refresh.</p>
        <div className="crm-save">
          <button className="btn primary" onClick={auth.refresh}>Check again</button>
          <button className="btn" onClick={auth.signOut}>Sign out</button>
        </div>
      </Screen>
    )
  return children
}
