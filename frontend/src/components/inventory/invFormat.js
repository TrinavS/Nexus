export const money = (n) =>
  n == null ? '—' : '₹' + Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export const money0 = (n) => (n == null ? '—' : '₹' + Math.round(Number(n)).toLocaleString('en-IN'))

export const day = (iso) => (iso ? String(iso).slice(0, 10) : '—')

export const label = (s) => (s ? String(s).replace(/_/g, ' ') : '')

const STATUS_CLASS = {
  active: 'green',
  discontinued: 'grey',
  draft: 'grey',
  ordered: 'blue',
  partially_received: 'amber',
  received: 'green',
  cancelled: 'red',
  inactive: 'grey',
}

export const statusClass = (s) => STATUS_CLASS[s] || 'grey'
