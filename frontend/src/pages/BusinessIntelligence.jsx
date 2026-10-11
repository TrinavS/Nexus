import { useState } from 'react'
import { api } from '../api'
import Icon from '../icons/Icon'
import Metric from '../components/ui/Metric'
import PageHeading from '../components/ui/PageHeading'
import PerformanceOverview from '../components/analytics/PerformanceOverview'
import TrajectoryChart from '../components/analytics/TrajectoryChart'
import { useToast } from '../context/toast'
import { useApi } from '../hooks/useApi'
import EvidenceList from '../components/ui/EvidenceList'

const CRM_STAGES = ['New lead', 'Qualified', 'Demo scheduled', 'Proposal sent', 'Negotiation', 'Customer', 'Lost']

const orderTotal = (order) => (order.items || []).reduce((sum, item) => sum + Number(item.price || 0) * Number(item.qty || 0), 0)
const money = (value) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(Number(value) || 0)
const percent = (value) => Number.isFinite(value) ? Number(value).toFixed(1) + '%' : '—'

function Bar({ value, max, color = 'violet' }) {
  const width = max > 0 ? Math.max(2, Math.min(100, (value / max) * 100)) : 0
  return <span className={'bi-bar-fill ' + color} style={{ width: width + '%' }} />
}

function numberOrZero(value) {
  return Number.isFinite(Number(value)) ? Number(value) : 0
}

export default function BusinessIntelligence() {
  const toast = useToast()
  const [report, setReport] = useState(null)
  const [reportLoading, setReportLoading] = useState(false)
  const [predictiveTab, setPredictiveTab] = useState('leads')
  const [insight, setInsight] = useState(null)
  const [insightLoading, setInsightLoading] = useState(false)
  const { data: crmSummary, error: crmSummaryError } = useApi('/api/crm/summary', { until: () => false, intervalMs: 15000 })
  const { data: crmData, error: crmError } = useApi('/api/crm/contacts?limit=500', { until: () => false, intervalMs: 15000 })
  const { data: marketingSummary, error: marketingError } = useApi('/api/marketing/summary', { until: () => false, intervalMs: 15000 })
  const { data: campaignData } = useApi('/api/marketing/campaigns', { until: () => false, intervalMs: 15000 })
  const { data: webinarSummary, error: webinarError } = useApi('/api/webinars/summary', { until: () => false, intervalMs: 15000 })
  const { data: webinarData } = useApi('/api/webinars/', { until: () => false, intervalMs: 15000 })
  const { data: predictiveOverview } = useApi('/api/predictive/overview', { until: () => false, intervalMs: 30000 })
  const { data: leadData } = useApi('/api/predictive/leads?limit=25', { until: () => false, intervalMs: 30000 })
  const { data: churnData } = useApi('/api/predictive/churn?limit=25', { until: () => false, intervalMs: 30000 })
  const { data: forecastData } = useApi('/api/predictive/forecast?days=90&months=3', { until: () => false, intervalMs: 30000 })
  const { data: anomalyData } = useApi('/api/predictive/anomalies?window=30', { until: () => false, intervalMs: 30000 })

  // Orders come from the server (saved by the Orders page); the example orders are left out of every figure.
  const { data: orderData } = useApi('/api/orders/state', { until: () => false, intervalMs: 15000 })
  const orders = (orderData?.orders ?? []).filter((order) => !order.sample)

  const contacts = crmData?.contacts ?? []
  const campaigns = campaignData?.campaigns ?? []
  const webinars = webinarData?.webinars ?? []
  const paidOrders = orders.filter((order) => order.payment === 'Paid')
  const revenue = paidOrders.reduce((sum, order) => sum + orderTotal(order), 0)
  const buyers = new Map()
  paidOrders.forEach((order) => {
    const key = String(order.email || order.customer || order.id).trim().toLowerCase()
    buyers.set(key, (buyers.get(key) || 0) + 1)
  })
  const repeatBuyers = [...buyers.values()].filter((count) => count > 1).length
  const clv = buyers.size ? revenue / buyers.size : null
  const repeatRate = buyers.size ? (repeatBuyers / buyers.size) * 100 : null
  const paidPlanContacts = contacts.filter((contact) => contact.plan && numberOrZero(contact.annualPrice) > 0 && ['Customer', 'Lost'].includes(contact.stage))
  const currentAccounts = paidPlanContacts.filter((contact) => contact.stage === 'Customer')
  const lostAccounts = paidPlanContacts.filter((contact) => contact.stage === 'Lost')
  const arr = currentAccounts.reduce((sum, contact) => sum + numberOrZero(contact.annualPrice), 0)
  const mrr = arr / 12
  const churnRate = paidPlanContacts.length ? (lostAccounts.length / paidPlanContacts.length) * 100 : null

  const campaignRows = campaigns.map((campaign) => {
    const attributed = orders.filter((order) => String(order.campaignId || '') === String(campaign.id))
    const converted = attributed.length
    const recipients = numberOrZero(campaign.recipients)
    return {
      ...campaign,
      attributedOrders: converted,
      attributedRevenue: attributed.filter((order) => order.payment === 'Paid').reduce((sum, order) => sum + orderTotal(order), 0),
      conversionRate: recipients ? (converted / recipients) * 100 : null,
    }
  })
  const campaignSent = numberOrZero(marketingSummary?.emailsSentTotal) || campaigns.reduce((sum, campaign) => sum + numberOrZero(campaign.stats?.sent), 0)
  const campaignClicks = campaigns.reduce((sum, campaign) => sum + numberOrZero(campaign.stats?.clicked), 0)
  const campaignOpens = campaigns.reduce((sum, campaign) => sum + numberOrZero(campaign.stats?.opened), 0)
  const campaignAttributedOrders = campaignRows.reduce((sum, campaign) => sum + campaign.attributedOrders, 0)
  const attributedRevenue = campaignRows.reduce((sum, campaign) => sum + campaign.attributedRevenue, 0)
  const webinarRegistrations = webinars.reduce((sum, webinar) => sum + numberOrZero(webinar.stats?.signedUp), 0)
  const webinarAttended = webinars.reduce((sum, webinar) => sum + numberOrZero(webinar.stats?.attended), 0)
  const completedWebinars = webinars.filter((webinar) => webinar.status === 'completed' && webinar.stats?.attendanceRate != null)
  const completedRegistrations = completedWebinars.reduce((sum, webinar) => sum + numberOrZero(webinar.stats?.signedUp), 0)
  const completedAttended = completedWebinars.reduce((sum, webinar) => sum + numberOrZero(webinar.stats?.attended), 0)
  const attendanceRate = completedRegistrations ? (completedAttended / completedRegistrations) * 100 : null
  const stageCounts = CRM_STAGES.map((stage) => ({ stage, count: numberOrZero(crmSummary?.byStage?.[stage]) }))
  const pipelineStages = stageCounts.filter((item) => !['Customer', 'Lost'].includes(item.stage))
  const maxPipelineStage = Math.max(1, ...pipelineStages.map((item) => item.count))
  const revenueBySource = (() => {
    const sources = new Map()
    paidOrders.forEach((order) => {
      const source = order.source || 'Unattributed'
      sources.set(source, (sources.get(source) || 0) + orderTotal(order))
    })
    return [...sources.entries()].map(([source, total]) => ({ source, total })).sort((a, b) => b.total - a.total)
  })()
  const maxSourceRevenue = Math.max(1, ...revenueBySource.map((item) => item.total))

  const reportMetrics = {
    revenue,
    mrr,
    arr,
    churnRate,
    churnedCustomers: crmData ? lostAccounts.length : null,
    campaigns: campaignData ? campaigns.length : null,
    attributedOrders: campaignAttributedOrders,
    emailsSent: marketingSummary || campaignData ? campaignSent : null,
    emailOpenRate: campaignSent ? (campaignOpens / campaignSent) * 100 : null,
    emailClickRate: campaignSent ? (campaignClicks / campaignSent) * 100 : null,
    customers: crmData ? currentAccounts.length : null,
    pipelineValue: crmSummary ? crmSummary.pipelineValue : null,
    registrations: webinarData ? webinarRegistrations : null,
    attended: webinarData ? webinarAttended : null,
    attendanceRate,
    averageLtv: clv,
    repeatCustomerRate: repeatRate,
  }

  async function generateReport() {
    setReportLoading(true)
    try {
      const response = await api('/api/analytics/report', { method: 'POST', body: JSON.stringify({ metrics: reportMetrics }) })
      setReport(response)
    } catch (error) {
      toast(error.message || 'Could not generate the report.')
    } finally {
      setReportLoading(false)
    }
  }

  const leads = leadData?.leads ?? []
  const atRiskAccounts = churnData?.accounts ?? []
  const salesForecast = forecastData?.sales
  const demandForecast = forecastData?.demand
  const anomalies = anomalyData?.anomalies ?? []

  async function generateInsights() {
    setInsightLoading(true)
    try {
      const response = await api('/api/predictive/insights', { method: 'POST', body: JSON.stringify({}) })
      setInsight(response)
    } catch (error) {
      toast(error.message || 'Could not generate insights.')
    } finally {
      setInsightLoading(false)
    }
  }

  const hasErrors = crmSummaryError || crmError || marketingError || webinarError

  return (
    <div className="bi-page">
      <PageHeading eyebrow="INSIGHTS" title="Business intelligence" desc="A consolidated view of company performance across your workspace." />
      <TrajectoryChart />
      <PerformanceOverview />
      <div className="demo-banner bi-source-banner">
        <Icon name="chart" />
        <span>Revenue and customer purchase metrics use the order records saved in this browser. Marketing, CRM and webinar metrics load from their workspace data.</span>
      </div>

      <div className="metrics bi-metrics">
        <Metric label="Paid order revenue" value={money(revenue)} note={paidOrders.length + ' paid orders · all recorded dates'} icon="rupee" />
        <Metric label="Monthly recurring revenue" value={money(mrr)} note={currentAccounts.length + ' CRM customers with annual plans' } icon="refresh" />
        <Metric label="Annual recurring revenue" value={money(arr)} note="From priced CRM customer plans" icon="chart" />
        <Metric label="CRM churn proxy" value={churnRate == null ? '—' : percent(churnRate)} note={lostAccounts.length + ' lost of ' + paidPlanContacts.length + ' plan accounts · lifetime share'} icon="undo" />
      </div>

      {hasErrors ? <div className="bi-error">Some workspace data could not be loaded. Available metrics are still shown.</div> : null}

      <div className="bi-grid">
        <section className="card bi-panel">
          <div className="section-heading"><div><h2>Revenue by sales channel</h2><p>Paid orders · recorded order totals</p></div><span className="bi-total">{money(revenue)}</span></div>
          {revenueBySource.length ? <div className="bi-bars">{revenueBySource.map((item) => <div className="bi-bar-row" key={item.source}><span>{item.source}</span><div className="bi-bar-track"><Bar value={item.total} max={maxSourceRevenue} /></div><b>{money(item.total)}</b></div>)}</div> : <div className="bi-empty">Paid orders will appear here once recorded.</div>}
        </section>

        <section className="card bi-panel">
          <div className="section-heading"><div><h2>Customer value & retention</h2><p>Calculated from paid order history</p></div><Icon name="users" /></div>
          <div className="bi-value-list">
            <div><span>Average realized customer LTV</span><b>{clv == null ? '—' : money(clv)}</b></div>
            <div><span>Repeat purchase rate</span><b>{repeatRate == null ? '—' : percent(repeatRate)}</b></div>
            <div><span>Unique purchasing customers</span><b>{buyers.size.toLocaleString()}</b></div>
            <div><span>Repeat customers</span><b>{repeatBuyers.toLocaleString()}</b></div>
          </div>
          <div className="bi-footnote">LTV is recorded paid order value per unique buyer; it is a realized-history estimate.</div>
        </section>

        <section className="card bi-panel">
          <div className="section-heading"><div><h2>CRM sales funnel</h2><p>{(crmSummary?.total ?? contacts.length).toLocaleString()} contacts · {money(numberOrZero(crmSummary?.pipelineValue))} open pipeline</p></div></div>
          <div className="bi-funnel">{pipelineStages.map((item) => <div className="bi-funnel-row" key={item.stage}><span>{item.stage}</span><div className="bi-bar-track"><Bar value={item.count} max={maxPipelineStage} /></div><b>{item.count}</b></div>)}</div>
          <div className="bi-funnel-foot"><span>Customers <b>{numberOrZero(crmSummary?.byStage?.Customer)}</b></span><span>Lost <b>{numberOrZero(crmSummary?.byStage?.Lost)}</b></span></div>
        </section>

        <section className="card bi-panel">
          <div className="section-heading"><div><h2>Marketing performance</h2><p>{campaigns.length} campaigns · activity from campaign records</p></div></div>
          <div className="bi-marketing-kpis"><div><b>{campaignSent.toLocaleString()}</b><span>Emails sent</span></div><div><b>{campaignSent ? percent((campaignOpens / campaignSent) * 100) : '—'}</b><span>Open rate</span></div><div><b>{campaignSent ? percent((campaignClicks / campaignSent) * 100) : '—'}</b><span>Click rate</span></div><div><b>{money(attributedRevenue)}</b><span>Attributed paid revenue</span></div></div>
          {campaignRows.length ? <div className="table-wrap"><table className="bi-table"><thead><tr><th>CAMPAIGN</th><th>CLICKS</th><th>ORDERS</th><th>CONVERSION</th><th>ATTRIBUTED REVENUE</th></tr></thead><tbody>{campaignRows.map((campaign) => <tr key={campaign.id}><td><b>{campaign.name}</b><small>{campaign.status}</small></td><td>{numberOrZero(campaign.stats?.clicked)}</td><td>{campaign.attributedOrders}</td><td>{campaign.conversionRate == null ? '—' : percent(campaign.conversionRate)}</td><td>{money(campaign.attributedRevenue)}</td></tr>)}</tbody></table></div> : <div className="bi-empty">Create campaigns to see open, click and attributed order metrics.</div>}
          <div className="bi-footnote">Order conversion is attributed when a campaign is selected during order creation. Conversion rate = attributed orders ÷ campaign recipients.</div>
        </section>

        <section className="card bi-panel">
          <div className="section-heading"><div><h2>Webinar registrations & attendance</h2><p>{webinarSummary?.total ?? webinars.length} webinars in the workspace</p></div></div>
          <div className="bi-webinar-kpis"><div><b>{webinarRegistrations.toLocaleString()}</b><span>Registrations</span></div><div><b>{webinarAttended.toLocaleString()}</b><span>Attended</span></div><div><b>{attendanceRate == null ? '—' : percent(attendanceRate)}</b><span>Completed webinar attendance</span></div></div>
          {webinars.length ? <div className="table-wrap"><table className="bi-table"><thead><tr><th>WEBINAR</th><th>STATUS</th><th>REGISTERED</th><th>ATTENDED</th><th>ATTENDANCE</th></tr></thead><tbody>{webinars.map((webinar) => <tr key={webinar.id}><td><b>{webinar.title}</b><small>{webinar.start}</small></td><td>{webinar.status}</td><td>{numberOrZero(webinar.stats?.signedUp)}</td><td>{numberOrZero(webinar.stats?.attended)}</td><td>{webinar.stats?.attendanceRate == null ? '—' : percent(webinar.stats.attendanceRate)}</td></tr>)}</tbody></table></div> : <div className="bi-empty">Webinar performance will appear when events are created.</div>}
        </section>

        <section className="card bi-panel bi-predictive">
          <div className="bi-predictive-head">
            <div className="section-heading">
              <div>
                <h2>Predictive analytics</h2>
                <p>Lead scores, churn risk, sales and demand forecasts, and anomaly detection from your workspace data.</p>
              </div>
            </div>
            <button className="btn" disabled={insightLoading} onClick={generateInsights}><Icon name={insightLoading ? 'refresh' : 'spark'} />{insightLoading ? 'Analysing…' : 'AI insights'}</button>
          </div>

          <div className="bi-predictive-kpis">
            <div><span>Open leads scored</span><b>{predictiveOverview ? predictiveOverview.leads.count : '—'}</b><small>{predictiveOverview ? predictiveOverview.leads.hot + ' grade A · avg ' + predictiveOverview.leads.average : ' '}</small></div>
            <div><span>Accounts at risk</span><b>{predictiveOverview ? predictiveOverview.churn.count : '—'}</b><small>{predictiveOverview ? predictiveOverview.churn.high + ' high · avg risk ' + predictiveOverview.churn.average : ' '}</small></div>
            <div><span>Anomalies · 30 days</span><b>{predictiveOverview ? predictiveOverview.anomalies.count : '—'}</b><small>{predictiveOverview ? predictiveOverview.anomalies.high + ' high severity' : ' '}</small></div>
          </div>

          <div className="bi-tabs" role="tablist">
            {[['leads', 'Lead scores'], ['churn', 'Churn risk'], ['sales', 'Sales forecast'], ['demand', 'Demand forecast'], ['anomalies', 'Anomalies']].map(([id, label]) => (
              <button key={id} role="tab" aria-selected={predictiveTab === id} className={predictiveTab === id ? 'active' : ''} onClick={() => setPredictiveTab(id)}>{label}</button>
            ))}
          </div>

          {predictiveTab === 'leads' && (leads.length ? (
            <div className="table-wrap"><table className="bi-table"><thead><tr><th>LEAD</th><th>STAGE</th><th>SCORE</th><th>TOP DRIVER</th><th>NEXT ACTION</th></tr></thead><tbody>{leads.map((lead) => (
              <tr key={lead.id}>
                <td><b>{lead.name}</b><small>{lead.company}</small></td>
                <td>{lead.stage}<small>{lead.plan || 'No plan'}{lead.annualPrice ? ' · ' + money(lead.annualPrice) : ''}</small></td>
                <td><span className={'bi-score ' + lead.grade.toLowerCase()}>{lead.score}<i>{lead.grade}</i></span></td>
                <td>{lead.drivers[0] ? lead.drivers[0].label : '—'}<small>{lead.drivers.map((driver) => (driver.points > 0 ? '+' : '') + driver.points).join(' · ')}</small></td>
                <td>{lead.action}</td>
              </tr>))}</tbody></table></div>
          ) : <div className="bi-empty">Leads appear here once your pipeline has open contacts.</div>)}

          {predictiveTab === 'churn' && (atRiskAccounts.length ? (
            <div className="table-wrap"><table className="bi-table"><thead><tr><th>ACCOUNT</th><th>STAGE</th><th>RISK</th><th>DRIVER</th><th>RETENTION ACTION</th></tr></thead><tbody>{atRiskAccounts.map((account) => (
              <tr key={account.id}>
                <td><b>{account.company}</b><small>{account.name}</small></td>
                <td>{account.stage}<small>{account.annualPrice ? money(account.annualPrice) + '/yr' : '—'}</small></td>
                <td><span className={'bi-band ' + account.band}>{account.risk}<i>{account.band}</i></span></td>
                <td>{account.drivers[0] ? account.drivers[0].label : '—'}</td>
                <td>{account.action}</td>
              </tr>))}</tbody></table></div>
          ) : <div className="bi-empty">Add priced accounts to the CRM to estimate churn risk.</div>)}

          {predictiveTab === 'sales' && (salesForecast ? (
            <>
              <div className="bi-forecast-buckets">{salesForecast.buckets.map((bucket) => (
                <div className="bi-forecast-card" key={bucket.days}><span>{bucket.label}</span><b>{money(bucket.expected)}</b><small>{money(bucket.low)} – {money(bucket.high)}</small></div>
              ))}</div>
              <div className="bi-value-list">
                <div><span>Weighted pipeline</span><b>{money(salesForecast.weightedPipeline)}</b></div>
                <div><span>Average deal value</span><b>{money(salesForecast.averageDealValue)}</b></div>
                <div><span>Monthly run-rate · trailing 90 days</span><b>{money(salesForecast.runRateMonthly)}</b></div>
                <div><span>Existing customers</span><b>{salesForecast.customers.toLocaleString()}</b></div>
              </div>
              <div className="bi-footnote">{salesForecast.assumptions.join(' ')}</div>
            </>
          ) : <div className="bi-empty">Loading forecast…</div>)}

          {predictiveTab === 'demand' && (demandForecast ? (
            <>
              <div className="bi-demand-kpis">{demandForecast.months.map((month) => (
                <div key={month.month}><b>{Math.round(month.units).toLocaleString()}</b><span>{month.month} · projected units</span></div>
              ))}</div>
              <div className="table-wrap"><table className="bi-table"><thead><tr><th>PRODUCT</th><th>AVG/MONTH</th><th>NEXT 3 MONTHS</th><th>STOCK</th><th>COVER</th><th>RISK</th></tr></thead><tbody>{demandForecast.products.map((product) => (
                <tr key={product.sku}>
                  <td><b>{product.name}</b><small>{product.sku} · {product.category}</small></td>
                  <td>{numberOrZero(product.avgMonthly)}</td>
                  <td>{product.forecast.map((value) => Math.round(value)).join(' · ')}</td>
                  <td>{product.stock}</td>
                  <td>{product.daysOfCover == null ? '—' : product.daysOfCover + ' days'}</td>
                  <td><span className={'bi-band ' + product.risk}>{product.risk}</span></td>
                </tr>))}</tbody></table></div>
              {!demandForecast.hasHistory ? <div className="bi-footnote">No order history yet — the forecast fills in as orders are recorded.</div> : null}
            </>
          ) : <div className="bi-empty">Loading demand forecast…</div>)}

          {predictiveTab === 'anomalies' && (anomalies.length ? (
            <div className="table-wrap"><table className="bi-table"><thead><tr><th>METRIC</th><th>DATE</th><th>OBSERVED</th><th>EXPECTED</th><th>DEVIATION</th><th>SEVERITY</th></tr></thead><tbody>{anomalies.map((anomaly, index) => (
              <tr key={index}>
                <td><b>{anomaly.metric}</b><small>{anomaly.direction}</small></td>
                <td>{anomaly.date}</td>
                <td>{numberOrZero(anomaly.observed).toLocaleString()}</td>
                <td>{numberOrZero(anomaly.expected).toLocaleString()}</td>
                <td>z = {anomaly.z}</td>
                <td><span className={'bi-band ' + anomaly.severity}>{anomaly.severity}</span></td>
              </tr>))}</tbody></table></div>
          ) : <div className="bi-empty">No unusual activity in the last 30 days.</div>)}

          {insight ? (
            <div className="bi-report-result">
              <p>{insight.summary}</p>
              <div className="bi-recommendations">{insight.recommendations.map((recommendation, index) => <div key={index}><span>{index + 1}</span><p>{recommendation}</p></div>)}</div>
              <small>Generated by {insight.generatedBy}</small>
            </div>
          ) : null}
        </section>

        <section className="card bi-report">
          <div className="bi-report-head"><div><span className="bi-report-icon"><Icon name="spark" /></span><div><h2>Evidence-based business report</h2><p>Deterministic summary and recommendations from aggregate workspace metrics.</p></div></div><button className="btn primary" disabled={reportLoading} onClick={generateReport}><Icon name={reportLoading ? 'refresh' : 'spark'} />{reportLoading ? 'Generating…' : 'Generate report'}</button></div>
          {report ? <div className="bi-report-result"><p>{report.summary}</p><div className="bi-recommendations">{report.recommendations.map((recommendation, index) => <div key={index}><span>{index + 1}</span><p>{recommendation}</p></div>)}</div><small>Generated by {report.generatedBy}</small><EvidenceList items={report.evidence} /></div> : <div className="bi-report-empty">The report uses only aggregate workspace metrics; unavailable values are omitted instead of treated as zero.</div>}
        </section>
      </div>
    </div>
  )
}
