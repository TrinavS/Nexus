export const auditEvents = [
  ['Search CRM records', 'Sales Agent searched 12 lead profiles', '9:42:08 AM', 'users'],
  ['Drafted outbound emails', '9 personalized drafts prepared · not sent', '9:42:14 AM', 'mail'],
  ['Approval requested', 'Human review required before email delivery', '9:42:15 AM', 'shield'],
  ['Retrieved invoice details', 'Finance Agent accessed INV-2084 in demo billing', '8:41:02 AM', 'file'],
  ['Agent policy checked', 'Refund amount exceeds $1,000 review threshold', '8:41:04 AM', 'check'],
]

export const activityRows = [
  ['Oct 12, 9:42:15', 'Sarah Chen', 'Sales Agent', 'Requested approval', 'Outbound emails', 'Pending'],
  ['Oct 12, 9:42:14', 'Sales Agent', 'Sales Agent', 'Drafted emails', '9 lead records', 'Success'],
  ['Oct 12, 8:41:04', 'Finance Agent', 'Finance Agent', 'Policy check', 'Refund · INV-2084', 'Review'],
  ['Oct 12, 8:41:02', 'Finance Agent', 'Finance Agent', 'Read invoice', 'INV-2084', 'Success'],
  ['Oct 11, 4:32:20', 'Procurement Agent', 'Procurement', 'Supplier search', 'Packaging vendors', 'Failed'],
]
