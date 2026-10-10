import { Link, useNavigate } from 'react-router-dom'
import Icon from '../icons/Icon'
import { useToast } from '../context/toast'

export default function Login() {
  const navigate = useNavigate()
  const toast = useToast()

  function signIn(e) {
    e.preventDefault()
    navigate('/')
    toast('Signed in to the demo workspace.')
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
          <div className="eyebrow">WELCOME BACK</div>
          <h1>Sign in to Nexus</h1>
          <p>Your business, moving forward with AI.</p>
          <form id="login-form" onSubmit={signIn}>
            <div className="field">
              <label htmlFor="email">Work email</label>
              <input id="email" type="email" defaultValue="sarah@northstar.studio" placeholder="you@company.com" required />
            </div>
            <div className="field">
              <label htmlFor="password">
                Password{' '}
                <button
                  className="forgot"
                  type="button"
                  onClick={() => toast('Password reset link sent · Demo only')}
                >
                  Forgot password?
                </button>
              </label>
              <input id="password" type="password" defaultValue="nexusdemo" placeholder="Enter your password" required />
            </div>
            <button type="submit" className="btn primary login-submit">
              Sign in <Icon name="arrow" size={13} />
            </button>
          </form>
          <div className="or-line">or continue with</div>
          <button className="btn google-btn" onClick={signIn}>
            <Icon name="google" size={16} /> Continue with Google
          </button>
          <div className="login-legal">
            By signing in, you agree to the <a href="#" style={{ color: '#6d58e6' }}>Terms of Service</a> and{' '}
            <a href="#" style={{ color: '#6d58e6' }}>Privacy Policy</a>.
            <br />
            Demo workspace · No real credentials are used.
          </div>
        </div>
      </section>
      <section className="login-right">
        <div className="login-art">
          <div className="glow"></div>
          <div className="orbit o1"></div>
          <div className="orbit o2"></div>
          <div className="orbit o3"></div>
          <div className="login-core">
            <Icon name="nexus" size={48} />
          </div>
          <div className="orbit-node n1">
            <Icon name="users" />
          </div>
          <div className="orbit-node n2">
            <Icon name="chart" />
          </div>
          <div className="orbit-node n3">
            <Icon name="mail" />
          </div>
          <div className="orbit-node n4">
            <Icon name="calendar" />
          </div>
          <div className="login-caption">
            <h2>Let your business run smarter.</h2>
            <p>
              Delegate repetitive work to AI agents, keep every decision visible, and stay in control of what happens next.
            </p>
          </div>
        </div>
      </section>
    </div>
  )
}
