export const STATUS_LABEL = { draft: 'Draft', scheduled: 'Scheduled', live: 'Live now', completed: 'Completed', cancelled: 'Cancelled' }
export const REG_LABEL = { registered: 'Registered', waitlisted: 'Waitlisted', attended: 'Attended', no_show: 'No-show', cancelled: 'Cancelled' }
export const KIND_LABEL = {
  confirmation: 'Confirmation', waitlist: 'Waitlist', promoted: 'Seat opened', reminder_1d: '1-day reminder', reminder_1h: '1-hour reminder',
  thanks: 'Thank you', missed: 'Missed you', cancelled: 'Cancelled',
}
// <input type="datetime-local"> wants YYYY-MM-DDTHH:MM
export const toInput = (iso) => (iso || '').slice(0, 16)
export const defaultStart = () => {
  const d = new Date(Date.now() + 7 * 864e5)
  d.setHours(10, 0, 0, 0)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}
