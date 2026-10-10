import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import Badge from '../components/ui/Badge'
import Icon from '../icons/Icon'
import LoadState from '../components/ui/LoadState'
import PageHeading from '../components/ui/PageHeading'
import ChangePlanModal from '../components/billing/ChangePlanModal'
import InvoiceModal from '../components/billing/InvoiceModal'
import PaymentModal from '../components/billing/PaymentModal'
import UsageMeters from '../components/billing/UsageMeters'
import { refreshBilling, usd } from '../components/billing/billingFormat'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'

// What the button on a plan card should say and do, given the current subscription.
function cta(plan, bill, interval, currentPrice) {
  const same = bill.plan === plan.id
  if (same && bill.interval === interval && !bill.pending) return { label: 'Current plan', disabled: true }
  if (bill.pending && !bill.pending.cancel && bill.pending.plan === plan.id && bill.pending.interval === interval) return { label: 'Scheduled', disabled: true }
  if (plan.id === 'free') {
    return bill.plan === 'free' || bill.cancelAtPeriodEnd ? { label: bill.cancelAtPeriodEnd ? 'Ending soon' : 'Current plan', disabled: true } : { label: 'Cancel plan', danger: true }
  }
  if (bill.plan === 'free') return { label: bill.trialUsed ? `Subscribe to ${plan.name}` : 'Start 14-day free trial', primary: true }
  if (same) return { label: interval === 'year' ? 'Switch to yearly' : 'Switch to monthly', primary: plan.price[interval] > currentPrice }
  return plan.price[interval] > currentPrice ? { label: 'Upgrade', primary: true } : { label: 'Downgrade' }
}

export default function Billing() {
  const toast = useToast()
  const navigate = useNavigate()
  const { data: bill, loading, error } = useApi('/api/billing', { until: () => false, intervalMs: 5000 })
  const { data: planData } = useApi('/api/billing/plans')
  const { data: invData } = useApi('/api/billing/invoices')
  const { data: custData } = useApi('/api/billing/customer-invoices')
  const [interval, setIntervalChoice] = useState('month')
  const [change, setChange] = useState(null) // { plan }
  const [paying, setPaying] = useState(false)
  const [invoice, setInvoice] = useState(null)

  const plans = planData?.plans ?? []
  const invoices = invData?.invoices ?? []
  const issued = custData?.invoices ?? []
  const current = plans.find((p) => p.id === bill?.plan)
  const pm = bill?.paymentMethod

  async function call(url, ok) {
    try {
      const r = await api(url, { method: 'POST' })
      toast(r.message || ok)
      refreshBilling()
    } catch (e) {
      toast(e.message)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="PLAN & PAYMENTS"
        title="Billing"
        desc="Your subscription, what you’ve used this period, and your invoices. Payments run in Stripe test mode, so no real money moves."
      />

      <LoadState loading={loading || !bill || !current} error={error}>
        {bill && current ? (
          <>
            {bill.status === 'past_due' ? (
              <div className="bill-banner red" role="alert">
                <span>
                  <b>Your last payment failed.</b> Paid features stay on until {bill.graceEnds}, then the workspace falls back to the Free plan.
                </span>
                <span className="bill-actions">
                  <button className="btn small" onClick={() => setPaying(true)}>Update payment method</button>
                  <button className="btn small primary" onClick={() => call('/api/billing/retry-payment', 'Payment retried.')}>Retry payment</button>
                </span>
              </div>
            ) : null}
            {bill.status === 'trialing' ? (
              <div className="bill-banner blue">
                <span>
                  <b>Free trial of {current.name}</b> ends on {bill.trialEnd} ({bill.daysLeft} day{bill.daysLeft === 1 ? '' : 's'} left). Then {usd(bill.upcoming?.amountCents ?? 0)} is charged to{' '}
                  {pm ? `${pm.brand} •••• ${pm.last4}` : 'your card'}.
                </span>
              </div>
            ) : null}
            {bill.pending && bill.status !== 'past_due' ? (
              <div className="bill-banner amber">
                <span>
                  {bill.pending.cancel ? (
                    <>Your plan ends on <b>{bill.periodEnd}</b> and you move to Free.</>
                  ) : (
                    <>Switching to <b>{plans.find((p) => p.id === bill.pending.plan)?.name}</b> on <b>{bill.periodEnd}</b>.</>
                  )}
                </span>
                <button className="btn small" onClick={() => call('/api/billing/resume', 'Change cancelled.')}>
                  {bill.pending.cancel ? 'Keep my plan' : 'Cancel this change'}
                </button>
              </div>
            ) : null}

            <div className="bill-top">
              <section className="card bill-card">
                <h2>Current plan</h2>
                <div className="bill-plan-name">
                  <b>{current.name}</b>
                  {bill.status === 'trialing' ? <Badge status="Trial" /> : bill.status === 'past_due' ? <Badge status="Past due" /> : <Badge status="Active" />}
                </div>
                <div className="bill-big">
                  {bill.plan === 'free' ? 'Free forever' : `${usd(current.price[bill.interval])} per ${bill.interval === 'month' ? 'month' : 'year'}`}
                </div>
                <div className="bill-dates">
                  Period: {bill.periodStart} – {bill.periodEnd}
                  <br />
                  {bill.upcoming ? <>Next invoice: <b>{usd(bill.upcoming.amountCents)}</b> on {bill.upcoming.date} ({bill.upcoming.description})</> : 'No upcoming charges.'}
                </div>
              </section>
              <section className="card bill-card">
                <h2>Payment method</h2>
                {pm ? (
                  <div className="bill-pm">
                    <span className="brand">{pm.brand.toUpperCase().slice(0, 4)}</span>
                    <span>
                      <b>{pm.brand} •••• {pm.last4}</b>
                      <small>Expires {pm.exp} · test card</small>
                    </span>
                  </div>
                ) : (
                  <p>No payment method yet. Add one to start a trial or upgrade.</p>
                )}
                <button className="btn small" onClick={() => setPaying(true)}>
                  <Icon name={pm ? 'refresh' : 'plus'} /> {pm ? 'Change card' : 'Add payment method'}
                </button>
              </section>
            </div>

            <div className="bill-top" style={{ gridTemplateColumns: 'minmax(0,1fr)' }}>
              <UsageMeters usage={bill.usage} />
            </div>

            <div className="bill-plans-head">
              <h2>Plans</h2>
              <div className="bill-seg" role="group" aria-label="Billing interval">
                <button className={interval === 'month' ? 'on' : ''} onClick={() => setIntervalChoice('month')}>Monthly</button>
                <button className={interval === 'year' ? 'on' : ''} onClick={() => setIntervalChoice('year')}>
                  Yearly<small>2 months free</small>
                </button>
              </div>
            </div>
            <div className="bill-plans">
              {plans.map((p) => {
                const price = p.price[interval]
                const action = cta(p, bill, interval, current.price[bill.interval])
                const isCurrent = bill.plan === p.id
                return (
                  <section className={'card bill-pcard' + (isCurrent ? ' current' : '')} key={p.id}>
                    {isCurrent ? <span className="bill-badge">Your plan</span> : null}
                    <h3>{p.name}</h3>
                    <div className="tag">{p.tagline}</div>
                    <div className="bill-price">
                      {price === 0 ? '$0' : usd(price)}
                      <small> / {interval === 'month' ? 'month' : 'year'}</small>
                    </div>
                    <div className="bill-sub">{interval === 'year' && price ? `${usd(Math.round(price / 12))} a month, billed yearly` : ''}</div>
                    <ul>
                      <li>{p.limits.tasks.toLocaleString()} tasks per period</li>
                      <li>{p.limits.workflows == null ? 'Unlimited' : p.limits.workflows} workflows</li>
                      <li>{p.limits.contacts == null ? 'Unlimited' : p.limits.contacts.toLocaleString()} CRM contacts</li>
                      <li>{p.limits.emails.toLocaleString()} emails per period (marketing and webinars)</li>
                      <li>{p.limits.webinars == null ? 'Unlimited' : p.limits.webinars} webinar{p.limits.webinars === 1 ? '' : 's'} per period, up to {p.limits.webinar_attendees.toLocaleString()} attendees each</li>
                      {p.features.slice(1).map((f) => (
                        <li key={f}>{f}</li>
                      ))}
                    </ul>
                    <button
                      className={'btn' + (action.primary ? ' primary' : '') + (action.danger ? ' danger' : '')}
                      disabled={action.disabled}
                      onClick={() => setChange({ plan: p.id, name: p.name })}
                    >
                      {action.label}
                    </button>
                  </section>
                )
              })}
            </div>

            <section className="card bill-card" style={{ marginBottom: 14 }}>
              <h2>Invoices</h2>
              <p>Every charge, including failed ones.</p>
              {invoices.length === 0 ? (
                <div style={{ color: '#9097a5', fontSize: 11, padding: '10px 0' }}>No invoices yet. You’ll see one here after your first payment.</div>
              ) : (
                <>
                  <div className="bill-inv head">
                    <span>NUMBER</span>
                    <span className="hide-sm">DESCRIPTION</span>
                    <span className="hide-sm">DATE</span>
                    <span style={{ textAlign: 'right' }}>AMOUNT</span>
                    <span>STATUS</span>
                  </div>
                  {invoices.map((i) => (
                    <div className="bill-inv" key={i.number}>
                      <button className="link-btn num" style={{ textAlign: 'left', padding: 0 }} onClick={() => setInvoice(i.number)}>
                        {i.number}
                      </button>
                      <span className="muted hide-sm" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{i.description}</span>
                      <span className="muted hide-sm">{i.date}</span>
                      <span className="amt">{usd(i.amountCents)}</span>
                      <Badge status={i.status === 'paid' ? 'Paid' : 'Failed'} />
                    </div>
                  ))}
                </>
              )}
            </section>

            <section className="card bill-card" style={{ marginBottom: 14 }}>
              <h2>Invoices you’ve issued</h2>
              <p>Invoices to your own customers, created by you or by the Nexus agent. Large ones wait for a manager’s approval first.</p>
              {issued.length === 0 ? (
                <div style={{ color: '#9097a5', fontSize: 11, padding: '10px 0' }}>
                  None yet. Ask in the Command Center: “Create an invoice for Northstar Studio for $750”.
                </div>
              ) : (
                <>
                  <div className="bill-inv head">
                    <span>NUMBER</span>
                    <span className="hide-sm">CUSTOMER</span>
                    <span className="hide-sm">CREATED</span>
                    <span style={{ textAlign: 'right' }}>AMOUNT</span>
                    <span>STATUS</span>
                  </div>
                  {issued.map((i) => (
                    <div className="bill-inv" key={i.number}>
                      <span className="num">
                        {i.taskId ? (
                          <button className="link-btn num" style={{ textAlign: 'left', padding: 0 }} onClick={() => navigate('/command?task=' + i.taskId)}>
                            {i.number}
                          </button>
                        ) : (
                          i.number
                        )}
                      </span>
                      <span className="muted hide-sm">{i.customer}</span>
                      <span className="muted hide-sm">{i.created} · {i.createdBy}</span>
                      <span className="amt">{usd(i.amountCents)}</span>
                      <Badge status={i.status === 'issued' ? 'Issued' : 'Refunded'} />
                    </div>
                  ))}
                </>
              )}
            </section>

            <section className="card bill-dev">
              <div>
                <b>Test clock · Stripe test mode</b>
                <p>
                  There’s no real calendar to wait on. Use this to jump to the end of the {bill.status === 'trialing' ? 'trial' : 'billing period'} now and see the
                  renewal, the charge, and what happens when a payment fails.
                </p>
              </div>
              <button className="btn" onClick={() => call('/api/billing/simulate/renewal', 'Renewed.')}>
                <Icon name="clock" /> {bill.status === 'trialing' ? 'End the trial now' : 'Renew now'}
              </button>
            </section>
          </>
        ) : null}
      </LoadState>

      {change ? (
        <ChangePlanModal plan={change.plan} planName={change.name} interval={change.plan === 'free' ? 'month' : interval} onAddCard={() => setPaying(true)} onClose={() => setChange(null)} />
      ) : null}
      {paying ? <PaymentModal current={pm} onClose={() => setPaying(false)} /> : null}
      {invoice ? <InvoiceModal number={invoice} onClose={() => setInvoice(null)} /> : null}
    </>
  )
}
