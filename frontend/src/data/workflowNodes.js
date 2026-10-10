export const nodes = [
  { name: 'New customer inquiry', type: 'TRIGGER', icon: 'mail', color: 'blue', detail: 'When a new email arrives' },
  { name: 'Retrieve CRM details', type: 'DATA RETRIEVAL', icon: 'search', color: '', detail: 'Find matching customer records' },
  { name: 'AI qualification', type: 'AI AGENT', icon: 'spark', color: '', detail: 'Classify intent and draft response' },
  { name: 'Discount exceeds 15%?', type: 'CONDITION', icon: 'filter', color: 'orange', detail: 'Route higher discounts to a manager' },
  { name: 'Manager approval', type: 'HUMAN APPROVAL', icon: 'shield', color: 'orange', detail: 'Required for discounts over 15%' },
  { name: 'Send response', type: 'ACTION', icon: 'send', color: 'green', detail: 'Send approved reply via email' },
]
