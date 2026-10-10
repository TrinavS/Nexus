import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../../icons/Icon'
import { useApi } from '../../hooks/useApi'
import { Bars, Delta, HBars } from './charts'

const money = (v) => '$' + Math.round(v).toLocaleString()
const usd = (cents) => '$' + (cents / 100).toLocaleString(undefined, { maximumFractionDigits: 0 })
const num = (v) => (v == null ? '—' : v.toLocaleString())
const pct = (v) => (v == null ? '—' : v + '%')
const dur = (s) => (s == null ? '—' : s < 60 ? `${s} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`)
const STATUS = { running: 'Running', paused: 'Paused', draft: 'Draft', completed: 'Completed', cancelled: 'Cancelled', pending_approval: 'Awaiting approval' }


// Orders are kept in this browser by the Orders page, so this panel reads them from there (the server never sees them).
const ORDER_KEY = 'nexus-order-operations-v1'
const readOrders = () => {
  try {
    return JSON.parse(localStorage.getItem(ORDER_KEY))?.orders ?? []
  } catch {
    return []
  }
}
const orderTotal = (o) => (o.items || []).reduce((a, i) => a + Number(i.price || 0) * Number(i.qty || 0), 0)
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const change = (value, previous) => ({ value, previous, change: previous ? Math.round((1000 * (value - previous)) / previous) / 10 : null })

function orderStats(orders, days) {
  const now = new Date()
  const edge = (n) => iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() - n + 1))
  const [start, prevStart, end] = [edge(days), edge(2 * days), iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1))]
  const inRange = (o, lo, hi) => o.date >= lo && o.date < hi
  const cur = orders.filter((o) => inRange(o, start, end))
  const prev = orders.filter((o) => inRange(o, prevStart, start))
  const paid = (list) => list.filter((o) => o.payment === 'Paid')
  const sum = (list) => list.reduce((a, o) => a + orderTotal(o), 0)
  const bySource = {}
  paid(cur).forEach((o) => (bySource[o.source || 'Unattributed'] = (bySource[o.source || 'Unattributed'] || 0) + orderTotal(o)))
  const attributed = paid(cur).filter((o) => o.campaignId)
  const series = Array.from({ length: days }, (_, i) => {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (days - 1 - i))
    return { date: iso(d), label: d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }), value: Math.round(sum(paid(cur).filter((o) => o.date === iso(d)))) }
  })
  return {
    revenue: change(Math.round(sum(paid(cur))), Math.round(sum(paid(prev)))), orders: change(cur.length, prev.length),
    aov: paid(cur).length ? Math.round(sum(paid(cur)) / paid(cur).length) : null, refunded: Math.round(sum(cur.filter((o) => o.payment === 'Refunded'))),
    pending: Math.round(sum(cur.filter((o) => o.payment === 'Pending'))), sources: Object.entries(bySource).map(([label, value]) => ({ label, value: Math.round(value) })).sort((a, b) => b.value - a.value),
    attributedRevenue: Math.round(sum(attributed)), attributedOrders: attributed.length, series, total: orders.length,
  }
}

function Kpi({ label, value, d, unit, good, note, to, icon }) {
  const navigate = useNavigate()
  return (
    <div className="card pf-kpi" role={to ? 'link' : undefined} tabIndex={to ? 0 : undefined} onClick={to ? () => navigate(to) : undefined} onKeyDown={to ? (e) => e.key === 'Enter' && navigate(to) : undefined} style={to ? { cursor: 'pointer' } : undefined}>
      <div className="pf-kpi-top">
        <span>{label}</span>
        <span className="metric-icon">
          <Icon name={icon} />
        </span>
      </div>
      <b>{value}</b>
      {d ? <Delta d={d} unit={unit} good={good} /> : <span className="pf-delta flat">{note}</span>}
    </div>
  )
}

export default function PerformanceOverview() {
  const [days, setDays] = useState(30)
  const navigate = useNavigate()
  const { data: r, error } = useApi('/api/analytics/overview?days=' + days, { until: () => false, intervalMs: 20000 })
  const [orders, setOrders] = useState(readOrders)
  useEffect(() => {
    const reload = () => setOrders(readOrders())
    window.addEventListener('storage', reload)
    window.addEventListener('nexus:changed', reload)
    return () => {
      window.removeEventListener('storage', reload)
      window.removeEventListener('nexus:changed', reload)
    }
  }, [])

  if (error) return <div className="bi-error">Couldn’t load the performance overview: {error}</div>
  if (!r) return <div style={{ padding: 16, color: '#9097a5' }}>Loading performance…</div>
  const { leads: L, subscription: S, campaigns: C, workflows: W, inbox: I, webinars: V } = r
  const funnel = L.funnel.filter((f) => !['Customer', 'Lost'].includes(f.stage))
  const O = orderStats(orders, days)

  return (
    <section className="pf" aria-label="Cross-module performance">
      <div className="pf-head">
        <div>
          <h2>Performance across modules</h2>
          <p>Counted from your real data and compared with the {days} days before. Sample contacts are left out.</p>
        </div>
        <div className="pf-head-actions">
          <div className="crm-seg" role="group" aria-label="Period">
            {[7, 30, 90].map((d) => (
              <button key={d} className={days === d ? 'on' : ''} onClick={() => setDays(d)}>
                {d} days
              </button>
            ))}
          </div>
          <a className="btn small" href={`/api/analytics/export?days=${days}`} download>
            <Icon name="file" /> Export CSV
          </a>
        </div>
      </div>

      <div className="pf-kpis">
        <Kpi label="New leads" value={num(L.newLeads.value)} d={L.newLeads} icon="users" to="/crm" />
        <Kpi label="Lead → customer rate" value={pct(L.conversionRate.value)} d={L.conversionRate} unit="pts" icon="chart" note={L.cohortSize ? '' : 'No new leads yet'} to="/crm" />
        <Kpi label="Subscription MRR" value={usd(S.mrrCents)} note={`${S.plan} plan · ${S.status.replace('_', ' ')}`} icon="dollar" to="/billing" />
        <Kpi label="Campaign click rate" value={pct(C.clickRate.value)} d={C.clickRate} unit="pts" icon="mail" note="No emails sent yet" to="/marketing" />
        <Kpi label="Workflow success rate" value={pct(W.successRate.value)} d={W.successRate} unit="pts" icon="workflow" note="No finished runs yet" to="/workflows?view=log" />
        <Kpi label="Hours saved (estimate)" value={W.hoursSaved.value} d={W.hoursSaved} icon="clock" to="/settings" />
      </div>

      {r.insights.length ? (
        <div className="card pf-insights">
          <h3>WHAT STANDS OUT</h3>
          {r.insights.map((i) => (
            <button key={i.text} className={'pf-insight ' + i.tone} onClick={() => navigate(i.link)}>
              <i /> <span>{i.text}</span> <Icon name="arrow" size={11} />
            </button>
          ))}
        </div>
      ) : null}

      <div className="pf-grid">
        <section className="card pf-panel">
          <div className="section-heading">
            <div>
              <h2>Lead conversion</h2>
              <p>From new lead to customer</p>
            </div>
          </div>
          <div className="pf-mini">
            <div><b>{num(L.won.value)}</b><span>Won</span><Delta d={L.won} suffix="" /></div>
            <div><b>{num(L.lost.value)}</b><span>Lost</span><Delta d={L.lost} good="down" suffix="" /></div>
            <div><b>{L.avgDaysToWin == null ? '—' : L.avgDaysToWin + ' d'}</b><span>Avg time to win</span></div>
            <div><b>{usd(L.pipelineValue * 100)}</b><span>Open pipeline / yr</span></div>
          </div>
          <Bars series={L.series} />
          <div className="pf-sub">PIPELINE NOW</div>
          <HBars rows={funnel.map((f) => ({ label: f.stage, value: f.count }))} />
          <div className="pf-sub">STAGE-BY-STAGE CONVERSION</div>
          <table className="bi-table">
            <thead><tr><th>STAGE</th><th>ENTERED</th><th>% OF NEW LEADS</th><th>AVG DAYS BEFORE MOVING ON</th></tr></thead>
            <tbody>
              {L.stages.map((s) => (
                <tr key={s.stage}>
                  <td><b>{s.stage}</b></td>
                  <td>{s.entered}</td>
                  <td>{s.ofNewLeads == null ? '—' : s.ofNewLeads + '%'}</td>
                  <td>{s.avgDaysInStage == null ? '—' : s.avgDaysInStage}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="pf-note">“Entered” counts people who moved into the stage (or were created in it) during these {days} days.</p>
          {L.moves.length ? (
            <>
              <div className="pf-sub">MOVES IN THIS PERIOD</div>
              <HBars rows={L.moves.map((m) => ({ label: m.move, value: m.count }))} color="green" />
            </>
          ) : null}
          {L.sources.length ? (
            <>
              <div className="pf-sub">WHERE NEW LEADS CAME FROM</div>
              <table className="bi-table">
                <thead><tr><th>SOURCE</th><th>LEADS</th><th>WON</th><th>RATE</th></tr></thead>
                <tbody>{L.sources.map((s) => <tr key={s.source}><td><b>{s.source}</b></td><td>{s.leads}</td><td>{s.won}</td><td>{pct(s.rate)}</td></tr>)}</tbody>
              </table>
            </>
          ) : <div className="bi-empty">New leads from the last {days} days will be broken down by source here.</div>}
        </section>

        <section className="card pf-panel">
          <div className="section-heading">
            <div>
              <h2>Subscription &amp; invoicing</h2>
              <p>Your Nexus plan, and the invoices you issue to customers</p>
            </div>
          </div>
          <div className="pf-mini">
            <div><b>{usd(S.mrrCents)}</b><span>MRR</span></div>
            <div><b>{usd(S.arrCents)}</b><span>ARR</span></div>
            <div><b>{usd(S.paid.value)}</b><span>Paid to Nexus</span><Delta d={S.paid} suffix="" good="down" /></div>
            <div><b>{S.failedPayments.value}</b><span>Failed payments</span></div>
          </div>
          <p className="pf-note">
            {S.plan} plan{S.cancelAtPeriodEnd ? ', ends' : ', renews'} {S.periodEnds}. MRR is the plan price (yearly plans divided by 12).
          </p>
          <div className="pf-sub">INVOICES YOU ISSUED</div>
          <div className="pf-mini">
            <div><b>{usd(S.issued.value)}</b><span>Issued</span><Delta d={S.issued} suffix="" /></div>
            <div><b>{S.invoicesIssued.value}</b><span>Invoices</span><Delta d={S.invoicesIssued} suffix="" /></div>
            <div><b>{usd(S.refunded.value)}</b><span>Refunded</span></div>
          </div>
          <Bars series={S.issuedSeries} color="#6fc3a0" />
          <div className="pf-sub">PLAN USAGE THIS PERIOD</div>
          <div className="pf-hbars">
            {S.usage.map((u) => (
              <div className="pf-hbar" key={u.key}>
                <span>{u.key}</span>
                <div className="pf-track"><i className={u.pct >= 80 ? 'red' : 'violet'} style={{ width: (u.limit ? Math.min(100, u.pct) : 6) + '%' }} /></div>
                <b>{u.used}{u.limit ? ` / ${u.limit}` : ' · unlimited'}</b>
              </div>
            ))}
          </div>
        </section>

        <section className="card pf-panel">
          <div className="section-heading">
            <div>
              <h2>Campaign success</h2>
              <p>Opens, clicks and unsubscribes are simulated</p>
            </div>
          </div>
          <div className="pf-mini">
            <div><b>{num(C.sent.value)}</b><span>Emails sent</span><Delta d={C.sent} suffix="" /></div>
            <div><b>{pct(C.openRate.value)}</b><span>Open rate</span><Delta d={C.openRate} unit="pts" suffix="" /></div>
            <div><b>{pct(C.clickRate.value)}</b><span>Click rate</span><Delta d={C.clickRate} unit="pts" suffix="" /></div>
            <div><b>{pct(C.unsubscribeRate.value)}</b><span>Unsubscribed</span><Delta d={C.unsubscribeRate} unit="pts" good="down" suffix="" /></div>
          </div>
          <Bars series={C.series} color="#7bb0ee" />
          {C.rows.length ? (
            <table className="bi-table">
              <thead><tr><th>CAMPAIGN</th><th>SENT</th><th>OPENED</th><th>CLICKED</th><th>UNSUB</th></tr></thead>
              <tbody>
                {C.rows.map((c) => (
                  <tr key={c.id} onClick={() => navigate('/marketing/' + c.id)} style={{ cursor: 'pointer' }}>
                    <td><b>{c.name}</b><small>{STATUS[c.status] || c.status} · {c.recipients} recipients</small></td>
                    <td>{c.sent}</td><td>{pct(c.openRate)}</td><td>{pct(c.clickRate)}</td><td>{c.unsubscribed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className="bi-empty">Launch a campaign to see how each one performs.</div>}
        </section>

        <section className="card pf-panel">
          <div className="section-heading">
            <div>
              <h2>Workflow outcomes</h2>
              <p>Automations, inquiry workflows, agent tasks and approvals</p>
            </div>
          </div>
          <div className="pf-mini">
            <div><b>{num(W.runs.value)}</b><span>Workflow runs</span><Delta d={W.runs} suffix="" /></div>
            <div><b>{pct(W.successRate.value)}</b><span>Success rate</span><Delta d={W.successRate} unit="pts" suffix="" /></div>
            <div><b>{W.failed.value}</b><span>Failed</span><Delta d={W.failed} good="down" suffix="" /></div>
            <div><b>{W.retries}</b><span>Retries</span></div>
          </div>
          <Bars series={W.completedSeries} second={W.failedSeries} color="#6fc3a0" />
          <p className="pf-note">Green = completed, red = failed. Typical run: {dur(W.avgDurationSec)}. {W.waiting ? `${W.waiting} still waiting or running.` : ''}</p>
          {W.failingSteps.length ? <p className="pf-note bad">Most failures: {W.failingSteps.map((s) => `“${s.step}” (${s.count})`).join(', ')}</p> : null}
          {W.byWorkflow.length ? (
            <table className="bi-table">
              <thead><tr><th>WORKFLOW</th><th>RUNS</th><th>FAILED</th><th>SUCCESS</th></tr></thead>
              <tbody>
                {W.byWorkflow.map((w) => (
                  <tr key={w.id} onClick={() => navigate('/workflows?wf=' + w.id)} style={{ cursor: 'pointer' }}>
                    <td><b>{w.name}</b><small>{w.status}</small></td><td>{w.runs}</td><td>{w.failed}</td><td>{pct(w.successRate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className="bi-empty">Runs of your workflows will be summarised here.</div>}
          <div className="pf-sub">AGENT TASKS &amp; APPROVALS</div>
          <div className="pf-mini">
            <div><b>{W.tasks.total.value}</b><span>Agent tasks</span><Delta d={W.tasks.total} suffix="" /></div>
            <div><b>{W.tasks.completed}</b><span>Completed</span></div>
            <div><b>{W.approvals.approved}/{W.approvals.approved + W.approvals.rejected}</b><span>Approved</span></div>
            <div><b>{W.approvals.avgMinutes == null ? '—' : W.approvals.avgMinutes + ' min'}</b><span>Avg decision time</span></div>
          </div>
        </section>


        <section className="card pf-panel">
          <div className="section-heading">
            <div>
              <h2>Order revenue</h2>
              <p>Paid orders recorded on the Orders page (kept in this browser)</p>
            </div>
          </div>
          {O.total === 0 ? (
            <div className="bi-empty">No orders recorded yet. Orders you add on the Orders page appear here.</div>
          ) : (
            <>
              <div className="pf-mini">
                <div><b>{money(O.revenue.value)}</b><span>Paid revenue</span><Delta d={O.revenue} suffix="" /></div>
                <div><b>{O.orders.value}</b><span>Orders</span><Delta d={O.orders} suffix="" /></div>
                <div><b>{O.aov == null ? '—' : money(O.aov)}</b><span>Average paid order</span></div>
                <div><b>{money(O.attributedRevenue)}</b><span>From campaigns ({O.attributedOrders})</span></div>
              </div>
              <Bars series={O.series} color="#6fc3a0" />
              <p className="pf-note">Pending {money(O.pending)} · refunded {money(O.refunded)} in this period.</p>
              {O.sources.length ? (
                <>
                  <div className="pf-sub">REVENUE BY CHANNEL</div>
                  <HBars rows={O.sources} format={money} />
                </>
              ) : null}
            </>
          )}
        </section>

        <section className="card pf-panel">
          <div className="section-heading">
            <div>
              <h2>Inbox</h2>
              <p>Customer conversations</p>
            </div>
          </div>
          <div className="pf-mini">
            <div><b>{I.conversations.value}</b><span>New</span><Delta d={I.conversations} suffix="" /></div>
            <div><b>{I.resolved.value}</b><span>Resolved</span><Delta d={I.resolved} suffix="" /></div>
            <div><b>{I.firstResponseMin.value == null ? '—' : I.firstResponseMin.value + ' min'}</b><span>First reply</span><Delta d={I.firstResponseMin} good="down" suffix="" /></div>
            <div><b>{I.openNow}</b><span>Open now ({I.urgentOpen} high priority)</span></div>
          </div>
          <Bars series={I.series} color="#f0b86a" />
          {I.byChannel.length ? <HBars rows={I.byChannel.map((c) => ({ label: c.label, value: c.count }))} total={I.conversations.value} /> : <div className="bi-empty">Conversations will be broken down by channel here.</div>}
        </section>

        <section className="card pf-panel">
          <div className="section-heading">
            <div>
              <h2>Webinars</h2>
              <p>Registrations and attendance</p>
            </div>
          </div>
          <div className="pf-mini">
            <div><b>{V.registrations.value}</b><span>Registrations</span><Delta d={V.registrations} suffix="" /></div>
            <div><b>{pct(V.attendanceRate.value)}</b><span>Attendance</span><Delta d={V.attendanceRate} unit="pts" suffix="" /></div>
            <div><b>{V.held}</b><span>Held</span></div>
            <div><b>{V.upcoming}</b><span>Upcoming</span></div>
          </div>
          <Bars series={V.series} color="#b79cff" />
        </section>
      </div>
    </section>
  )
}
