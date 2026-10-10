// Helpers for an automation's steps: a list where a condition holds two more lists (then / else).

export const walk = (steps, fn) =>
  steps.forEach((s) => {
    fn(s)
    if (s.type === 'condition') {
      walk(s.then, fn)
      walk(s.else, fn)
    }
  })

export const allIds = (steps) => {
  const ids = []
  walk(steps, (s) => ids.push(s.id))
  return ids
}

export const countSteps = (steps) => allIds(steps).length

export const findStep = (steps, id) => {
  let found = null
  walk(steps, (s) => s.id === id && (found = s))
  return found
}

// Replace the step with this id (fn returns the new step), anywhere in the tree.
export const updateStep = (steps, id, fn) =>
  steps.map((s) => {
    if (s.id === id) return fn(s)
    return s.type === 'condition' ? { ...s, then: updateStep(s.then, id, fn), else: updateStep(s.else, id, fn) } : s
  })

export const removeStep = (steps, id) =>
  steps
    .filter((s) => s.id !== id)
    .map((s) => (s.type === 'condition' ? { ...s, then: removeStep(s.then, id), else: removeStep(s.else, id) } : s))

// Insert into the list named by `where`: null = the top level, otherwise { parent: <condition id>, branch: 'then' | 'else' }.
export const insertStep = (steps, where, index, step) => {
  if (!where) return [...steps.slice(0, index), step, ...steps.slice(index)]
  return steps.map((s) => {
    if (s.type !== 'condition') return s
    if (s.id === where.parent) {
      const list = s[where.branch]
      return { ...s, [where.branch]: [...list.slice(0, index), step, ...list.slice(index)] }
    }
    return { ...s, then: insertStep(s.then, where, index, step), else: insertStep(s.else, where, index, step) }
  })
}

export const moveStep = (steps, id, dir) => {
  const i = steps.findIndex((s) => s.id === id)
  if (i >= 0) {
    const j = i + dir
    if (j < 0 || j >= steps.length) return steps
    const next = [...steps]
    ;[next[i], next[j]] = [next[j], next[i]]
    return next
  }
  return steps.map((s) => (s.type === 'condition' ? { ...s, then: moveStep(s.then, id, dir), else: moveStep(s.else, id, dir) } : s))
}

// The action steps whose outputs {{steps.<id>.<key>}} a given step may use: earlier steps on its own path (not the other branch).
export const stepsBefore = (steps, targetId) => {
  const seen = []
  const go = (list, visible) => {
    for (const s of list) {
      if (s.id === targetId) return visible
      if (s.type === 'action') visible = [...visible, s]
      if (s.type === 'condition') {
        const r = go(s.then, visible) || go(s.else, visible)
        if (r) return r
      }
    }
    return null
  }
  return go(steps, seen) || seen
}

export const uniqueId = (steps, prefix = 's') => {
  const used = new Set(allIds(steps))
  let n = used.size + 1
  while (used.has(prefix + n)) n++
  return prefix + n
}

export function newAction(steps, action) {
  const params = {}
  for (const p of action.params) params[p.key] = p.default || ''
  return { id: uniqueId(steps), type: 'action', action: action.id, name: action.label, params, onError: 'stop' }
}
export const newCondition = (steps) => ({
  id: uniqueId(steps, 'c'), type: 'condition', name: 'Condition', match: 'all', rules: [{ left: '', op: '==', right: '' }], then: [], else: [],
})
export const newDelay = (steps) => ({ id: uniqueId(steps, 'd'), type: 'delay', name: 'Wait', amount: 1, unit: 'hours' })
export const newApproval = (steps) => ({ id: uniqueId(steps, 'a'), type: 'approval', name: 'Manager approval', note: '' })

const OP_WORDS = { '==': 'is', '!=': 'is not', '>': '>', '>=': '≥', '<': '<', '<=': '≤', contains: 'contains', not_contains: "doesn't contain", starts_with: 'starts with', is_empty: 'is empty', is_not_empty: 'is not empty' }
const bare = (t) => String(t || '').replace(/\{\{\s*(trigger|steps|run)\.?([^}]*)\}\}/g, (_, root, rest) => (root === 'trigger' ? rest : `${rest.replace('.', ' → ')}`)).trim()
export const ruleText = (r) => `${bare(r.left) || '…'} ${OP_WORDS[r.op] || r.op}${['is_empty', 'is_not_empty'].includes(r.op) ? '' : ' ' + (bare(r.right) || '…')}`

export function summary(step, actions) {
  if (step.type === 'delay') return `Wait ${step.amount} ${step.unit}`
  if (step.type === 'approval') return step.note || 'A manager decides before it continues'
  if (step.type === 'condition') return step.rules.map(ruleText).join(step.match === 'any' ? ' or ' : ' and ')
  const a = actions[step.action]
  const first = a?.params.map((p) => step.params[p.key]).find((v) => v)
  return first ? bare(first).slice(0, 90) : a?.description || ''
}

export const TRIGGER_ICON = { manual: 'play', webhook: 'link', schedule: 'clock', event: 'bolt' }
export const MODULE_ICON = {
  CRM: 'users', Inbox: 'chat', Billing: 'dollar', Marketing: 'mail', Webinars: 'calendar', Email: 'send', Notifications: 'bell', AI: 'spark', Reports: 'chart', Flow: 'workflow', Approvals: 'shield',
}

export const RUN_STATUS = { queued: 'Starting', running: 'Running', waiting: 'Waiting', completed: 'Completed', failed: 'Failed', cancelled: 'Cancelled', rejected: 'Rejected' }
export const fmtDuration = (s) => (s == null ? '' : s < 1 ? '<1 s' : s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`)

// {{trigger.x}} choices for the trigger, then each earlier step's outputs.
export function variablesFor(trigger, steps, targetId, catalog, sample) {
  const out = []
  const ev = trigger.type === 'event' ? catalog.events.find((e) => e.id === trigger.event) : null
  if (ev) ev.fields.forEach((f) => out.push({ group: 'From the trigger', label: f.label, token: `{{trigger.${f.key}}}` }))
  else Object.keys(sample || {}).forEach((k) => out.push({ group: 'From the trigger', label: k, token: `{{trigger.${k}}}` }))
  if (trigger.type === 'schedule') out.push({ group: 'From the trigger', label: 'When it was due', token: '{{trigger.scheduled_for}}' })
  const byId = Object.fromEntries(catalog.actions.map((a) => [a.id, a]))
  for (const s of stepsBefore(steps, targetId)) {
    const a = byId[s.action]
    a?.outputs.forEach((o) => out.push({ group: `From “${s.name}”`, label: o.label, token: `{{steps.${s.id}.${o.key}}}` }))
  }
  return out
}
