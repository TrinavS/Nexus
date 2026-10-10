// short code + colours for each channel badge
export const CHANNEL_STYLE = {
  email: ['EM', '#edf3ff', '#34609f'],
  whatsapp: ['WA', '#e9f7f0', '#177e59'],
  webchat: ['WC', '#f1eeff', '#6b54e3'],
  instagram: ['IG', '#fff0f6', '#b43a75'],
  messenger: ['MS', '#e8f4ff', '#2b6cb0'],
}
export const PRIORITY_STYLE = {
  urgent: ['#fff0f1', '#c64b5d'],
  high: ['#fff5df', '#b67b19'],
  normal: ['#f1f2f5', '#778092'],
  low: ['#f1f2f5', '#a2a8b4'],
}
export const PRIORITIES = ['low', 'normal', 'high', 'urgent']
export const STATUS_LABEL = { open: 'Open', pending: 'Waiting on customer', resolved: 'Resolved' }
export const SENTIMENT_LABEL = { positive: 'Positive', neutral: 'Neutral', negative: 'Negative' }
export const initialsOf = (name) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?'

// Messages people can try the inbox with. Clearly examples, only used by the "Try an incoming message" control.
export const EXAMPLES = [
  { label: 'Pricing question (new lead)', channel: 'email', from: 'jordan@brightpath.example', name: 'Jordan Reyes', company: 'BrightPath', subject: 'Pricing for a team of 25',
    message: 'Hi, we are looking at Nexus for our team of 25. What does pricing look like, and could we get a demo next week?' },
  { label: 'Double charge (refund)', channel: 'whatsapp', from: '+1 415 555 0188', name: 'Casey Lin', company: '',
    subject: '', message: 'I was charged twice for my invoice this month. Please refund the duplicate payment, this is really frustrating.' },
  { label: 'Site is down (urgent)', channel: 'webchat', from: 'visitor-4821', name: 'Website visitor', company: '', subject: '',
    message: 'Our dashboard is down and we cannot log in. This is urgent, please help ASAP.' },
  { label: 'Nice feedback', channel: 'instagram', from: '@happy.customer', name: 'Happy Customer', company: '', subject: '',
    message: 'Love the new reporting feature, thanks for shipping it!' },
]
