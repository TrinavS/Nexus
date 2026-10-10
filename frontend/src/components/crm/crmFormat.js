export const STAGE_STYLE = {
  'New lead': ['#edf3ff', '#4778d3'],
  Qualified: ['#f1eeff', '#6b54e3'],
  'Demo scheduled': ['#e8f6fb', '#217f9c'],
  'Proposal sent': ['#fff5df', '#b67b19'],
  Negotiation: ['#fdeee8', '#c05a2c'],
  Customer: ['#e9f7f0', '#21966d'],
  Lost: ['#f1f2f5', '#7c8497'],
}

export const money = (n) => (n == null ? '—' : '₹' + Math.round(n).toLocaleString('en-IN'))
export const initials = (name) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?'
