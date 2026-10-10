// Saving only what a person changed, and merging it with what others saved. Mirrors backend/src/orders.py (merge, canon).

export const ORDER_FIELDS = ['customer', 'email', 'date', 'status', 'payment', 'billingSynced', 'assignee', 'source', 'campaignId', 'campaignName', 'items', 'shipment', 'sample']
export const PRODUCT_FIELDS = ['name', 'category', 'price', 'stock']

// A stable text form of a value, so 48 and 48.0, or keys in a different order, compare equal.
const canon = (v) => {
  if (Array.isArray(v)) return '[' + v.map(canon).join(',') + ']'
  if (v && typeof v === 'object') return '{' + Object.keys(v).sort().map((k) => JSON.stringify(k) + ':' + canon(v[k])).join(',') + '}'
  return JSON.stringify(v === undefined ? null : v)
}
export const same = (a, b) => canon(a) === canon(b)
const sameFields = (a, b, fields) => fields.every((f) => same(a?.[f], b?.[f]))

// The records that differ between what was last saved (`base`) and now (`mine`), each with the version it started from.
export function changes(base, mine, key, fields) {
  const b = new Map(base.map((x) => [x[key], x]))
  const m = new Map(mine.map((x) => [x[key], x]))
  const out = []
  for (const k of new Set([...b.keys(), ...m.keys()])) {
    if (b.has(k) && m.has(k) && sameFields(b.get(k), m.get(k), fields)) continue
    out.push({ base: b.get(k) ?? null, mine: m.get(k) ?? null })
  }
  return out
}

const noteKey = (n) => [n.order, n.type, n.time].join('|')
export const newNotifications = (base, mine) => {
  const known = new Set(base.map(noteKey))
  return mine.filter((n) => !known.has(noteKey(n)))
}

export const pending = (base, mine) => ({
  orders: changes(base.orders, mine.orders, 'id', ORDER_FIELDS),
  products: changes(base.products, mine.products, 'sku', PRODUCT_FIELDS),
  notifications: newNotifications(base.notifications, mine.notifications),
  lastSync: mine.lastSync !== base.lastSync ? mine.lastSync : '',
})
export const hasPending = (p) => p.orders.length > 0 || p.products.length > 0 || p.notifications.length > 0 || p.lastSync !== ''

function merge3(base, mine, theirs, fields) {
  const out = { ...theirs }
  for (const f of fields) {
    if (same(base?.[f], mine?.[f])) continue            // I didn't touch it: take what is saved now
    if (same(theirs?.[f], base?.[f]) || same(theirs?.[f], mine?.[f])) out[f] = mine[f]
  }
  return out
}

function rebaseList(oldBase, local, saved, key, fields) {
  const b = new Map(oldBase.map((x) => [x[key], x]))
  const l = new Map(local.map((x) => [x[key], x]))
  const result = []
  for (const theirs of saved) {
    const id = theirs[key]
    result.push(l.has(id) && b.has(id) ? merge3(b.get(id), l.get(id), theirs, fields) : theirs)
  }
  const known = new Set(saved.map((x) => x[key]))
  // created here after the save started, and not saved yet
  const fresh = local.filter((x) => !b.has(x[key]) && !known.has(x[key]))
  return [...fresh, ...result]
}

// After a save: what the screen shows = what the server now holds + anything edited here while the save was running.
export function rebase(oldBase, local, saved, renamed = {}) {
  const orders = local.orders.map((o) => (renamed[o.id] ? { ...o, id: renamed[o.id] } : o))
  const old = { ...oldBase, orders: oldBase.orders.map((o) => (renamed[o.id] ? { ...o, id: renamed[o.id] } : o)) }
  const notifications = [...saved.notifications]
  const have = new Set(notifications.map(noteKey))
  for (const n of local.notifications) if (!have.has(noteKey(n))) notifications.unshift(n)
  return {
    orders: rebaseList(old.orders, orders, saved.orders, 'id', ORDER_FIELDS),
    products: rebaseList(oldBase.products, local.products, saved.products, 'sku', PRODUCT_FIELDS),
    notifications,
    lastSync: local.lastSync !== oldBase.lastSync ? local.lastSync : saved.lastSync || local.lastSync,
  }
}
