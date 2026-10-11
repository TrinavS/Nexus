import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, setTokenProvider } from '../api'
import { AuthContext } from './context'
import { configured, supabase } from './supabase'

// Who is signed in. `status`: loading | signedOut | ready | pending | unconfigured | error.
// When the backend runs with AUTH_REQUIRED=0 it answers /api/me without a token, and the app opens straight to the demo workspace.
const DEMO_KEY = 'nexus-demo-token'
const readDemo = () => {
  try {
    return localStorage.getItem(DEMO_KEY)
  } catch {
    return null
  }
}

export default function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [me, setMe] = useState(null)
  const [status, setStatus] = useState('loading')
  const [error, setError] = useState('')
  const [demoToken, setDemoToken] = useState(readDemo)

  useEffect(() => {
    setTokenProvider(() => session?.access_token || demoToken || null)
  }, [session, demoToken])

  useEffect(() => {
    // A request came back 401 (session expired or revoked): go back to the sign-in screen.
    const out = () => setStatus('signedOut')
    window.addEventListener('nexus:signed-out', out)
    return () => window.removeEventListener('nexus:signed-out', out)
  }, [])

  const loadMe = useCallback(async (sess, demo = readDemo()) => {
    try {
      const bearer = sess?.access_token || demo
      const res = await fetch((import.meta.env.VITE_API_URL || '') + '/api/me', { cache: 'no-store', headers: bearer ? { Authorization: 'Bearer ' + bearer } : {} })
      const body = await res.json().catch(() => ({}))
      if (res.status === 401) {
        if (demo) localStorage.removeItem(DEMO_KEY)
        return setStatus('signedOut')
      }
      if (!res.ok) {
        setError(body.error || 'Could not load your account.')
        return setStatus('error')
      }
      setMe(body)
      setStatus(body.pending ? 'pending' : 'ready')
    } catch {
      setError('Could not reach the Nexus server.')
      setStatus('error')
    }
  }, [])

  useEffect(() => {
    if (!supabase) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      loadMe(null, readDemo())
      return undefined
    }
    let live = true
    supabase.auth.getSession().then(({ data }) => {
      if (!live) return
      setSession(data.session)
      loadMe(data.session, readDemo())
    })
    const { data: sub } = supabase.auth.onAuthStateChange((_event, sess) => {
      setSession(sess)
      if (!sess) {
        if (!readDemo()) {
          setMe(null)
          setStatus('signedOut')
        }
      } else {
        loadMe(sess)
      }
    })
    return () => {
      live = false
      sub.subscription.unsubscribe()
    }
  }, [loadMe])

  const value = useMemo(
    () => ({
      status, me, error, session, configured,
      demoSignIn: (key) => api('/api/auth/demo-login', { method: 'POST', body: JSON.stringify({ account: key }) }).then(({ token }) => {
        localStorage.setItem(DEMO_KEY, token)
        setDemoToken(token)
        return loadMe(null, token)
      }),
      can: (permission) => !me || !me.authRequired || me.permissions.includes(permission),
      refresh: () => loadMe(session),
      signIn: (email, password) => supabase.auth.signInWithPassword({ email, password }),
      signUp: (email, password, fullName) => supabase.auth.signUp({ email, password, options: { data: { full_name: fullName } } }),
      signInWithGoogle: () => supabase.auth.signInWithOAuth({ provider: 'google', options: { redirectTo: window.location.origin } }),
      signOut: async () => {
        try {
          localStorage.removeItem(DEMO_KEY)
        } catch { /* storage unavailable */ }
        setDemoToken(null)
        if (supabase) await supabase.auth.signOut()
        setSession(null)
        setMe(null)
        setStatus('signedOut')
      },
    }),
    [status, me, error, session, loadMe],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
