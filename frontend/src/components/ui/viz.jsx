// Small, dependency-free visual pieces shared by the redesigned pages. All of them take real numbers and
// draw nothing misleading when there is no data: an empty series renders a flat baseline, not a made-up curve.

// A tiny trend line. `values` is a plain number array (e.g. the daily series from /api/analytics/overview).
export function Sparkline({ values = [], color = '#7357ff', width = 96, height = 30 }) {
  const v = values.map((n) => Number(n) || 0)
  if (v.length < 2 || v.every((n) => n === 0)) {
    return (
      <svg className="spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
        <line x1="0" y1={height - 2} x2={width} y2={height - 2} stroke="#e3e6ee" strokeWidth="2" strokeLinecap="round" strokeDasharray="2 5" />
      </svg>
    )
  }
  const max = Math.max(...v)
  const min = Math.min(...v)
  const span = max - min || 1
  const pts = v.map((n, i) => [(i / (v.length - 1)) * (width - 4) + 2, height - 4 - ((n - min) / span) * (height - 8)])
  const line = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ')
  const area = `${line} L${pts[pts.length - 1][0].toFixed(1)} ${height} L${pts[0][0].toFixed(1)} ${height} Z`
  const last = pts[pts.length - 1]
  return (
    <svg className="spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <path d={area} fill={color} opacity="0.1" />
      <path d={line} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={last[0]} cy={last[1]} r="2.6" fill="#fff" stroke={color} strokeWidth="2" />
    </svg>
  )
}

// A circular score, like a health score: `value` 0-100, or null for "not enough data yet".
export function Ring({ value, size = 96, stroke = 9, label, color }) {
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const has = value != null && Number.isFinite(value)
  const pct = has ? Math.max(0, Math.min(100, value)) : 0
  const tone = color || (!has ? '#d9dce5' : pct >= 75 ? '#21966d' : pct >= 45 ? '#d19a2a' : '#c64b5d')
  return (
    <div className="ring" style={{ width: size, height: size }} role="img" aria-label={has ? `${label || 'Score'} ${Math.round(pct)} out of 100` : `${label || 'Score'} not available yet`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#eef0f5" strokeWidth={stroke} />
        {has ? (
          <circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            fill="none"
            stroke={tone}
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={`${(pct / 100) * c} ${c}`}
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        ) : null}
      </svg>
      <div className="ring-num">
        <b>{has ? Math.round(pct) : '—'}</b>
        {label ? <small>{label}</small> : null}
      </div>
    </div>
  )
}

// A labelled horizontal bar. `value` and `max` are numbers; `tone` picks the colour.
export function Bar({ value, max = 100, tone = 'violet' }) {
  const w = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0
  return (
    <span className="vbar" aria-hidden="true">
      <i className={tone} style={{ width: w + '%' }} />
    </span>
  )
}

// "+12%" / "-4%" next to a figure. `change` is a percentage or null (no earlier period to compare with).
export function Delta({ change, goodWhenUp = true }) {
  if (change == null || !Number.isFinite(change)) return <span className="delta flat">no earlier period</span>
  if (Math.abs(change) < 0.05) return <span className="delta flat">no change</span>
  const up = change > 0
  const good = up === goodWhenUp
  return (
    <span className={'delta ' + (good ? 'good' : 'bad')}>
      {up ? '▲' : '▼'} {Math.abs(change).toFixed(Math.abs(change) >= 10 ? 0 : 1)}%
    </span>
  )
}

// A person-style avatar made from initials, in a colour picked from the name so it stays the same everywhere.
export function Avatar({ name = '', size = 28 }) {
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((s) => s[0].toUpperCase())
    .join('')
  let h = 0
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) % 360
  return (
    <span className="avatar-chip" style={{ width: size, height: size, fontSize: size * 0.4, background: `hsl(${h} 55% 92%)`, color: `hsl(${h} 45% 32%)` }}>
      {initials || '?'}
    </span>
  )
}

// Friendly empty state: an icon-free sentence plus an optional action, so a blank panel still tells you what to do next.
export function Empty({ title, children, action }) {
  return (
    <div className="empty">
      <b>{title}</b>
      {children ? <p>{children}</p> : null}
      {action}
    </div>
  )
}
