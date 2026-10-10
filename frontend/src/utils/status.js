export function statusClass(status) {
  const x = status.toLowerCase()
  if (x.includes('complete') || x === 'paid' || x === 'attended') return 'complete'
  if (x.includes('live')) return 'running'
  if (x === 'scheduled' || x === 'registered') return 'progress'
  if (x.includes('no-show') || x.includes('no show')) return 'failed'
  if (x.includes('waitlist')) return 'pending'
  if (x.includes('past due')) return 'failed'
  if (x.includes('trial')) return 'progress'
  if (x.includes('approved')) return 'approved'
  if (x.includes('progress')) return 'progress'
  if (x.includes('running')) return 'running'
  if (x.includes('awaiting') || x.includes('pending')) return 'pending'
  if (x.includes('failed')) return 'failed'
  if (x.includes('reject') || x.includes('cancel')) return 'rejected'
  if (x.includes('connected')) return 'connected'
  if (x.includes('active')) return 'connected'
  return 'idle'
}
