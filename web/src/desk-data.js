export const reasons = {
  damaged: 'Damaged item',
  missing: 'Missing delivery or item',
  duplicate_charge: 'Duplicate charge',
  changed_mind: 'Changed mind',
  other: 'Other',
}
export const urgencies = { low: 'Low', normal: 'Normal', high: 'High' }

export function money(value) {
  if (value === null || value === '') return '—'
  const [whole, cents] = value.split('.')
  return `${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${cents} EGP`
}

const timestamp = new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short' })
const shortDate = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric' })

export function dateTime(value) {
  return timestamp.format(new Date(value))
}

export function queueDate(value) {
  return shortDate.format(new Date(value))
}

export function isReviewable(refund) {
  return ['received', 'triaged'].includes(refund.status)
}

export function isClosed(refund) {
  return ['paid', 'rejected', 'failed'].includes(refund.status)
}

export function statusFor(refund) {
  if (refund.payment_state === 'unconfirmed') return ['Needs reconciliation', 'warning']
  if (isReviewable(refund) && refund.approval_count > 0) return ['Second approval', 'warning']
  if (refund.status === 'received' && refund.triage_state === 'manual') return ['Manual review', 'warning']
  return {
    received: ['Received', 'neutral'],
    triaged: ['Triaged', 'blue'],
    approved: ['Payment pending', 'blue'],
    paid: ['Paid', 'success'],
    rejected: ['Rejected', 'neutral'],
    failed: ['Payment failed', 'danger'],
  }[refund.status]
}
