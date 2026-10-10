// Small SVG charts: no chart library needed for a few bars and lines.

export function Delta({ d, unit = '%', good = 'up', suffix = 'vs previous' }) {
  if (!d || d.change == null) return <span className="pf-delta flat">{d && d.previous != null ? `${suffix}: ${d.previous}` : 'No earlier data'}</span>
  const up = d.change > 0
  const flat = d.change === 0
  const positive = flat ? null : (up && good === 'up') || (!up && good === 'down')
  return (
    <span className={'pf-delta ' + (flat ? 'flat' : positive ? 'good' : 'bad')}>
      {flat ? '→' : up ? '▲' : '▼'} {Math.abs(d.change)}
      {unit === 'pts' ? ' pts' : '%'} {suffix}
    </span>
  )
}

// Bars, one per day. `series` is [{label, value}]. With `second`, a failed/other series is stacked in red.
export function Bars({ series, second, height = 96, color = '#a18aff' }) {
  const max = Math.max(1, ...series.map((s, i) => s.value + (second?.[i]?.value || 0)))
  const w = 100 / series.length
  const total = series.reduce((a, s) => a + s.value, 0) + (second ? second.reduce((a, s) => a + s.value, 0) : 0)
  return (
    <div className="pf-chart">
      <svg viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" role="img" aria-label={`Daily counts, ${total} in total`} style={{ height }}>
        {series.map((s, i) => {
          const h = (s.value / max) * (height - 4)
          const h2 = second ? ((second[i]?.value || 0) / max) * (height - 4) : 0
          return (
            <g key={s.date || i}>
              <title>{`${s.label}: ${s.value}${second ? `, ${second[i]?.value || 0} failed` : ''}`}</title>
              <rect x={i * w + w * 0.12} width={w * 0.76} y={height - h} height={Math.max(h, s.value ? 1 : 0.6)} fill={s.value ? color : '#eceef4'} rx="0.6" />
              {h2 ? <rect x={i * w + w * 0.12} width={w * 0.76} y={height - h - h2} height={h2} fill="#d9667a" rx="0.6" /> : null}
            </g>
          )
        })}
      </svg>
      <div className="pf-axis">
        <span>{series[0]?.label}</span>
        <span>{series[series.length - 1]?.label}</span>
      </div>
    </div>
  )
}

export function HBars({ rows, total, color = 'violet', format = (v) => v }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  return (
    <div className="pf-hbars">
      {rows.map((r) => (
        <div className="pf-hbar" key={r.label}>
          <span title={r.label}>{r.label}</span>
          <div className="pf-track">
            <i className={color} style={{ width: Math.max(r.value ? 2 : 0, (r.value / max) * 100) + '%' }} />
          </div>
          <b>
            {format(r.value)}
            {total ? <small> {Math.round((100 * r.value) / total)}%</small> : null}
          </b>
        </div>
      ))}
    </div>
  )
}
