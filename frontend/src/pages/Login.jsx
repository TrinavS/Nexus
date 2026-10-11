import { useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import { useAuth } from '../auth/context'
import { useApi } from '../hooks/useApi'

export default function Login() {
  const auth = useAuth()
  const [mode, setMode] = useState('in')
  const [form, setForm] = useState({ name: '', email: '', password: '' })
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState({ kind: '', text: '' })
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  const { data: demo } = useApi('/api/auth/demo-accounts')
  const [entering, setEntering] = useState('')

  if (auth.status === 'ready' || auth.status === 'pending') return <Navigate to="/" replace />

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setMessage({ kind: '', text: '' })
    const { data, error } = mode === 'in' ? await auth.signIn(form.email, form.password) : await auth.signUp(form.email, form.password, form.name)
    setBusy(false)
    if (error) return setMessage({ kind: 'error', text: error.message })
    if (mode === 'up' && !data.session) setMessage({ kind: 'ok', text: 'Check your email and confirm your address, then sign in. An admin then gives you access.' })
  }

  async function enterDemo(key) {
    setEntering(key)
    setMessage({ kind: '', text: '' })
    try {
      await auth.demoSignIn(key)
    } catch (e) {
      setMessage({ kind: 'error', text: e.message })
    }
    setEntering('')
  }

  async function google() {
    const { error } = await auth.signInWithGoogle()
    if (error) setMessage({ kind: 'error', text: error.message })
  }

  return (
    <div className="login-page">
      <section className="login-left">
        <Link className="brand" to="/">
          <span className="brand-mark">
            <Icon name="nexus" size={21} />
          </span>
          <span className="brand-name-wrap">
            <span className="brand-name">NEXUS</span>
            <span className="brand-sub">AI BUSINESS PLATFORM</span>
          </span>
        </Link>
        <div className="login-form-wrap">
          <div className="eyebrow">{mode === 'in' ? 'WELCOME BACK' : 'CREATE YOUR ACCOUNT'}</div>
          <h1>{mode === 'in' ? 'Sign in to Nexus' : 'Sign up for Nexus'}</h1>
          <p>Your business, moving forward with AI.</p>
          {demo?.enabled ? (
            <div className="demo-accounts" aria-label="Demo accounts">
              <div className="eyebrow">TRY A DEMO ACCOUNT</div>
              <p className="demo-hint">No password needed. Each person has a different role, so you can see what each is allowed to do.</p>
              {demo.accounts.map((a) => (
                <button key={a.key} type="button" className="demo-account" disabled={!!entering} onClick={() => enterDemo(a.key)}>
                  <span className="avatar">{a.name.split(' ').map((w) => w[0]).join('')}</span>
                  <span className="demo-who">
                    <b>{a.name}</b>
                    <small>{a.about}</small>
                  </span>
                  <span className="demo-role">{entering === a.key ? 'Signing in…' : a.role}</span>
                </button>
              ))}
              <div className="or-line">or sign in with your own account</div>
            </div>
          ) : null}
          {!auth.configured && !demo?.enabled ? (
            <div className="login-note" role="alert">
              Sign-in isn’t set up yet. Add <code>VITE_SUPABASE_URL</code> and <code>VITE_SUPABASE_ANON_KEY</code> to <code>frontend/.env</code>, then restart the frontend.
            </div>
          ) : null}
          <form id="login-form" onSubmit={submit}>
            {mode === 'up' ? (
              <div className="field">
                <label htmlFor="name">Your name</label>
                <input id="name" required maxLength={80} value={form.name} onChange={set('name')} placeholder="Sarah Chen" autoComplete="name" />
              </div>
            ) : null}
            <div className="field">
              <label htmlFor="email">Work email</label>
              <input id="email" type="email" required value={form.email} onChange={set('email')} placeholder="you@company.com" autoComplete="email" />
            </div>
            <div className="field">
              <label htmlFor="password">Password</label>
              <input id="password" type="password" required minLength={mode === 'up' ? 8 : 1} value={form.password} onChange={set('password')} placeholder={mode === 'up' ? 'At least 8 characters' : 'Enter your password'} autoComplete={mode === 'in' ? 'current-password' : 'new-password'} />
            </div>
            {message.text ? <div className={'login-note ' + message.kind} role="alert">{message.text}</div> : null}
            <button type="submit" className="btn primary login-submit" disabled={busy || !auth.configured} title={auth.configured ? undefined : 'Add the Supabase keys to use your own account'}>
              {busy ? 'Please wait…' : mode === 'in' ? 'Sign in' : 'Create account'} <Icon name="arrow" size={13} />
            </button>
          </form>
          <div className="or-line">or continue with</div>
          <button className="btn google-btn" onClick={google} disabled={!auth.configured}>
            <Icon name="google" size={16} /> Continue with Google
          </button>
          <div className="login-legal">
            {mode === 'in' ? (
              <>New here? <button className="link-btn" onClick={() => setMode('up')}>Create an account</button></>
            ) : (
              <>Already have an account? <button className="link-btn" onClick={() => setMode('in')}>Sign in</button></>
            )}
            <br />
            The first person to sign up becomes the workspace owner. Everyone after that waits for an admin to give them a role.
          </div>
        </div>
      </section>
    </div>
  )
}
