import { LIMIT_LABELS } from './billingFormat'

export default function UsageMeters({ usage }) {
  return (
    <section className="card bill-card">
      <h2>Usage</h2>
      <p>What your plan allows. Tasks reset every billing period; workflows and contacts are totals.</p>
      {Object.entries(usage).map(([key, { used, limit }]) => {
        const pct = limit == null ? 0 : Math.min(100, Math.round((used / limit) * 100))
        const cls = limit != null && used >= limit ? 'full' : pct >= 80 ? 'warn' : ''
        return (
          <div className="bill-meter" key={key}>
            <div className="bill-meter-top">
              <span>{LIMIT_LABELS[key]}</span>
              <span>
                <b>{used.toLocaleString()}</b> {limit == null ? '· unlimited' : `of ${limit.toLocaleString()}`}
              </span>
            </div>
            <div className="bill-bar" role="progressbar" aria-label={LIMIT_LABELS[key]} aria-valuenow={used} aria-valuemin={0} aria-valuemax={limit ?? undefined}>
              <i className={cls} style={{ width: limit == null ? '6%' : pct + '%' }} />
            </div>
            {limit != null && used >= limit ? <div className="bill-hint">Limit reached. Upgrade to add more.</div> : null}
          </div>
        )
      })}
    </section>
  )
}
