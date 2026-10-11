// Everything the builder knows about step types. The server is the authority on validity;
// `problems` mirrors its rules so mistakes show up while editing instead of on save.

export const TYPES = {
  trigger: { label: 'Trigger', icon: 'bolt', color: 'blue', blurb: 'Starts the workflow' },
  retrieval: { label: 'Data lookup', icon: 'search', color: '', blurb: 'Find the customer in the CRM' },
  agent: { label: 'AI step', icon: 'spark', color: '', blurb: 'Classify the message and draft a reply' },
  condition: { label: 'Condition', icon: 'filter', color: 'orange', blurb: 'Skip steps unless a rule is met' },
  approval: { label: 'Human approval', icon: 'shield', color: 'orange', blurb: 'Pause until a manager decides' },
  action: { label: 'Send reply', icon: 'send', color: 'green', blurb: 'Send the drafted reply' },
}

export const INSERTABLE = ['retrieval', 'agent', 'condition', 'approval', 'action']

export const FIELDS = {
  discount_pct: { label: 'Requested discount (%)', numeric: true },
  annual_price: { label: 'Customer annual price (₹)', numeric: true },
  intent: { label: 'What the customer wants', numeric: false },
}
export const INTENTS = ['pricing', 'renewal', 'support', 'other']
export const OPS = [
  ['>', 'is more than'],
  ['>=', 'is at least'],
  ['<', 'is less than'],
  ['<=', 'is at most'],
  ['==', 'is'],
]

const NEW_NODE = {
  retrieval: { name: 'Look up customer', detail: 'Find the customer in the CRM', config: { source: 'crm' } },
  agent: { name: 'AI step', detail: 'Classify the message and draft a reply', config: { instructions: '' } },
  condition: { name: 'Check a rule', detail: 'Skip the next step unless the rule is met', config: { field: 'discount_pct', op: '>', value: 15, skip: 1 } },
  approval: { name: 'Manager approval', detail: 'A manager reviews before continuing', config: { required: true, note: '' } },
  action: { name: 'Send reply', detail: 'Send the drafted reply', config: {} },
}

export function newNode(type) {
  const base = NEW_NODE[type]
  return { id: 'n' + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), type, name: base.name, detail: base.detail, config: { ...base.config } }
}

// A condition can only skip steps that exist after it.
export function normalize(nodes) {
  return nodes.map((n, i) =>
    n.type === 'condition' && nodes.length - i - 1 > 0
      ? { ...n, config: { ...n.config, skip: Math.min(Math.max(1, n.config.skip || 1), nodes.length - i - 1) } }
      : n,
  )
}

export function ruleText(c) {
  const op = OPS.find(([o]) => o === c.op)?.[1] ?? c.op
  return `${FIELDS[c.field]?.label ?? c.field} ${op} ${c.value}`
}

export function summary(node) {
  const c = node.config
  switch (node.type) {
    case 'trigger':
      return 'Starts a run from a test or a webhook'
    case 'retrieval':
      return 'Source: CRM'
    case 'agent':
      return c.instructions ? c.instructions.slice(0, 70) + (c.instructions.length > 70 ? '…' : '') : 'No instructions yet'
    case 'condition':
      return ruleText(c)
    case 'approval':
      return c.required ? 'Pauses for a manager' : 'Switched off · step is left out'
    default:
      return 'Sends the reviewed safe-template reply (demo mode)'
  }
}

// -> [{ id, text }]
export function problems(nodes) {
  const out = []
  const seen = []
  if (nodes[0]?.type !== 'trigger' || nodes.filter((n) => n.type === 'trigger').length !== 1) {
    out.push({ id: nodes[0]?.id, text: 'A workflow must start with exactly one trigger.' })
  }
  if (nodes.length < 2) out.push({ id: nodes[0]?.id, text: 'Add at least one more step after the trigger.' })
  nodes.forEach((n, i) => {
    const c = n.config
    if (!n.name.trim()) out.push({ id: n.id, text: 'Every step needs a name.' })
    if (n.type === 'action' && !seen.includes('agent')) out.push({ id: n.id, text: `“${n.name}” sends a reply, so an AI step must come before it.` })
    if (n.type === 'condition') {
      if (!seen.includes('agent')) out.push({ id: n.id, text: `“${n.name}” reads what the AI step found, so it must come after one.` })
      if (c.field === 'annual_price' && !seen.includes('retrieval')) out.push({ id: n.id, text: `“${n.name}” uses the customer’s price, so a data lookup must come first.` })
      if (FIELDS[c.field]?.numeric && (c.value === '' || Number.isNaN(Number(c.value)))) out.push({ id: n.id, text: `“${n.name}” needs a number to compare against.` })
      if (nodes.length - i - 1 < 1) out.push({ id: n.id, text: `“${n.name}” needs at least one step after it to skip.` })
    }
    seen.push(n.type)
  })
  return out
}
