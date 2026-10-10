import { useState } from 'react'
import { Area, Bar, CartesianGrid, ComposedChart, Line, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useApi } from '../../hooks/useApi'

// Categorical slots 1-4 of the validated palette, in order. Forecast is neutral on purpose: it is an estimate, not a category.
const C = { invoices: '#2a78d6', orders: '#eb6834', open: '#1baf7a', weighted: '#eda100', forecast: '#6f7686' }
const INK = '#52514e'
const GRID = '#eceef3'
const money = (v) => '₹' + Math.round(v || 0).toLocaleString('en-IN')
const short = (v) => (Math.abs(v) >= 1000 ? '₹' + +(v / 1000).toFixed(1) + 'k' : '₹' + Math.round(v))

function Key({ color, label, hatch, line }) {
  return (
    <span className="tj-key">
      <i style={{ background: hatch ? `repeating-linear-gradient(135deg, ${color} 0 2px, transparent 2px 5px)` : color, height: line ? 3 : 10, borderRadius: line ? 2 : 3 }} />
      {label}
    </span>
  )
}

function Tip({ active, payload, kind }) {
  if (!active || !payload?.length) return null
  const r = payload[0].payload
  const forecast = r.kind === 'forecast'
  return (
    <div className="tj-tip" role="status">
      <b>{r.month || r.label}</b>
      {forecast ? <span className="tj-est">Estimate</span> : null}
      {kind === 'revenue' && !forecast ? (
        <>
          <p><i style={{ background: C.invoices }} />Invoices <em>{money(r.invoices)}</em></p>
          <p><i style={{ background: C.orders }} />Paid orders <em>{money(r.orders)}</em></p>
          <p className="tj-total">Total <em>{money(r.revenue)}</em></p>
        </>
      ) : null}
      {kind === 'revenue' && forecast ? (
        <>
          <p>Expected <em>{money(r.expected)}</em></p>
          <p>Range <em>{money(r.low)} – {money(r.high)}</em></p>
          <p>From run-rate <em>{money(r.baseline)}</em></p>
          <p>From open deals <em>{money(r.fromPipeline)}</em></p>
        </>
      ) : null}
      {kind === 'pipeline' && !forecast ? (
        <>
          <p><i style={{ background: C.open }} />Open pipeline <em>{money(r.pipelineValue)}</em></p>
          <p><i style={{ background: C.weighted }} />Weighted by stage <em>{money(r.pipelineWeighted)}</em></p>
          <p>Open leads <em>{r.pipelineCount}</em></p>
          <p>New leads / won <em>{r.newLeads} / {r.won}</em></p>
        </>
      ) : null}
      {kind === 'pipeline' && forecast ? <p className="tj-note">No separate pipeline forecast. Deals expected to close are in the revenue outlook above.</p> : null}
    </div>
  )
}

export default function TrajectoryChart() {
  const [months, setMonths] = useState(6)
  const [table, setTable] = useState(false)
  const { data, error, loading } = useApi('/api/analytics/trajectory?months=' + months, { until: () => false, intervalMs: 30000 })

  const points = data
    ? [
        ...data.history.map((r) => ({ ...r, kind: 'actual' })),
        ...data.outlook.map((o) => ({ ...o, kind: 'forecast', month: o.label, revenue: null })),
      ]
    : []
  const empty = data && !data.history.some((r) => r.revenue || r.pipelineValue || r.pipelineCount) && !data.outlook.some((o) => o.expected)
  const firstForecast = data?.outlook[0]?.label
  const last = points.length ? points[points.length - 1].label : null

  const axes = (hideX) => [
    <CartesianGrid key="g" vertical={false} stroke={GRID} />,
    <XAxis key="x" dataKey="label" scale="band" tick={hideX ? false : { fontSize: 10, fill: INK }} axisLine={{ stroke: GRID }} tickLine={false} height={hideX ? 6 : 24} interval={0} />,
    <YAxis key="y" width={46} tick={{ fontSize: 10, fill: INK }} tickLine={false} axisLine={false} tickFormatter={short} />,
  ]
  const shade = <ReferenceArea x1={firstForecast} x2={last} fill={C.forecast} fillOpacity={0.06} stroke="none" />
  const today = <ReferenceLine x={data?.today} stroke="#9aa1ae" strokeWidth={1} label={{ value: 'Today', position: 'insideTopLeft', fontSize: 9, fill: INK }} />

  return (
    <section className="card tj" aria-label="Revenue and lead pipeline trajectory">
      <div className="section-heading">
        <div>
          <h2>Revenue &amp; lead pipeline trajectory</h2>
          <p>Where revenue and the open pipeline have been, and what the forecast expects for the next 90 days</p>
        </div>
        <div className="tj-ctl">
          <div className="crm-seg" role="group" aria-label="Months of history">
            {[3, 6].map((m) => (
              <button key={m} className={months === m ? 'on' : ''} aria-pressed={months === m} onClick={() => setMonths(m)}>
                {m} months
              </button>
            ))}
          </div>
          <button className="link-btn" onClick={() => setTable((t) => !t)}>{table ? 'Show chart' : 'View as table'}</button>
        </div>
      </div>

      {error ? <div className="bi-error">Couldn’t load the trajectory: {error}</div> : null}
      {loading && !data ? <div className="crm-sub">Loading…</div> : null}

      {data ? (
        <>
          <ul className="tj-summary">
            {data.summary.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>

          {empty ? (
            <div className="tj-empty">Nothing to plot yet. Revenue appears once invoices are issued or orders are paid, and the pipeline once leads have a stage and a price.</div>
          ) : table ? (
            <div className="table-wrap">
              <table className="crm-table tj-table">
                <thead>
                  <tr><th>PERIOD</th><th>INVOICES</th><th>PAID ORDERS</th><th>REVENUE</th><th>OPEN PIPELINE</th><th>WEIGHTED</th><th>OPEN LEADS</th><th>NEW / WON</th></tr>
                </thead>
                <tbody>
                  {data.history.map((r) => (
                    <tr key={r.key}><td>{r.label}</td><td>{money(r.invoices)}</td><td>{money(r.orders)}</td><td>{money(r.revenue)}</td><td>{money(r.pipelineValue)}</td><td>{money(r.pipelineWeighted)}</td><td>{r.pipelineCount}</td><td>{r.newLeads} / {r.won}</td></tr>
                  ))}
                  {data.outlook.map((o) => (
                    <tr key={o.label}><td>{o.label} <span className="tj-est">Estimate</span></td><td colSpan={2}>{money(o.baseline)} run-rate + {money(o.fromPipeline)} open deals</td><td>{money(o.expected)} <span className="crm-sub">({money(o.low)} – {money(o.high)})</span></td><td colSpan={4} /></tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <>
              <div className="tj-legend" aria-label="Legend">
                <Key color={C.invoices} label="Invoices" />
                <Key color={C.orders} label="Paid orders" />
                <Key color={C.forecast} label="Forecast (expected)" hatch />
                <Key color={C.open} label="Open pipeline" line />
                <Key color={C.weighted} label="Pipeline weighted by stage" line />
              </div>
              <div className="tj-panel-title">Revenue per month</div>
              <div className="tj-chart" role="img" aria-label={'Revenue by month. ' + data.summary.join(' ')}>
                <ResponsiveContainer width="100%" height={210}>
                  <ComposedChart data={points} syncId="trajectory" margin={{ top: 8, right: 8, left: 0, bottom: 0 }} barCategoryGap="30%">
                    <defs>
                      <pattern id="tj-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                        <rect width="6" height="6" fill="#fff" />
                        <line x1="0" y1="0" x2="0" y2="6" stroke={C.forecast} strokeWidth="2.5" />
                      </pattern>
                    </defs>
                    {axes()}
                    {shade}
                    {today}
                    <Tooltip content={<Tip kind="revenue" />} cursor={{ fill: '#f4f5f8' }} />
                    <Bar dataKey="invoices" stackId="r" fill={C.invoices} stroke="#fff" strokeWidth={2} maxBarSize={24} isAnimationActive={false} />
                    <Bar dataKey="orders" stackId="r" fill={C.orders} stroke="#fff" strokeWidth={2} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
                    <Bar dataKey="expected" fill="url(#tj-hatch)" stroke={C.forecast} strokeWidth={1} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
              <div className="tj-panel-title">Open lead pipeline at each month-end</div>
              <div className="tj-chart" role="img" aria-label={'Open pipeline value by month. ' + data.summary.join(' ')}>
                <ResponsiveContainer width="100%" height={170}>
                  <ComposedChart data={points} syncId="trajectory" margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    {axes()}
                    {shade}
                    {today}
                    <Tooltip content={<Tip kind="pipeline" />} cursor={{ stroke: '#c9ccd6' }} />
                    <Area dataKey="pipelineValue" type="monotone" stroke="none" fill={C.open} fillOpacity={0.1} connectNulls={false} isAnimationActive={false} />
                    <Line dataKey="pipelineValue" type="monotone" stroke={C.open} strokeWidth={2} dot={{ r: 4, fill: C.open, stroke: '#fff', strokeWidth: 2 }} activeDot={{ r: 5, stroke: '#fff', strokeWidth: 2 }} connectNulls={false} isAnimationActive={false} />
                    <Line dataKey="pipelineWeighted" type="monotone" stroke={C.weighted} strokeWidth={2} dot={{ r: 4, fill: C.weighted, stroke: '#fff', strokeWidth: 2 }} activeDot={{ r: 5, stroke: '#fff', strokeWidth: 2 }} connectNulls={false} isAnimationActive={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </>
          )}

          <details className="tj-assume">
            <summary>How these numbers are made</summary>
            <ul>
              {data.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </details>
        </>
      ) : null}
    </section>
  )
}
