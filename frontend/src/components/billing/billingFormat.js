export const usd = (cents) => {
  const dollars = cents / 100
  return '₹' + dollars.toLocaleString(undefined, { minimumFractionDigits: cents % 100 === 0 ? 0 : 2, maximumFractionDigits: 2 })
}
export const LIMIT_LABELS = { tasks: 'Tasks this period', workflows: 'Workflows', contacts: 'CRM contacts', emails: 'Emails this period (marketing and webinars)', webinars: 'Webinars this period' }
export const refreshBilling = () => window.dispatchEvent(new Event('nexus:changed'))
