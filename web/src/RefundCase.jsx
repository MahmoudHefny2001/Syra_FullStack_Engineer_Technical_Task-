import { Check, Clock3, MessageSquare, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { request } from './api.js'
import { dateTime, isReviewable, money, reasons, statusFor, urgencies } from './desk-data.js'

export function Status({ refund }) {
  const [label, tone] = statusFor(refund)
  return <span className={`status ${tone}`}><span aria-hidden="true" />{label}</span>
}

export default function RefundCase({ refund, orders, agent, onUpdate }) {
  const [draft, setDraft] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const reviewable = isReviewable(refund)
  const canEdit = reviewable && refund.approval_count === 0
  const alreadyApproved = refund.approvals.some((approval) => approval.agent === agent.username)
  const saved = {
    order: refund.order_number ?? '',
    amount: refund.amount ?? '',
    reason_category: refund.reason_category || 'other',
    urgency: refund.urgency || 'normal',
    reply: refund.reply,
  }
  const values = canEdit && draft ? draft.values : saved
  const dirty = Object.keys(saved).some((field) => saved[field] !== values[field])
  const revision = dirty ? draft.revision : refund.review_revision
  const stale = dirty && revision !== refund.review_revision
  const order = orders.find((candidate) => candidate.number === values.order)

  function edit(event) {
    setDraft({ revision, values: { ...values, [event.target.name]: event.target.value } })
    setError('')
  }

  function copySuggestion() {
    const { suggestion } = refund
    setDraft({
      revision,
      values: {
        order: orders.some((item) => item.number === suggestion.order_number)
          ? suggestion.order_number : saved.order,
        amount: suggestion.amount ?? '',
        reason_category: suggestion.reason_category,
        urgency: suggestion.urgency,
        reply: suggestion.reply,
      },
    })
    setError('')
  }

  async function submit(action) {
    setBusy(true)
    setError('')
    try {
      const result = await request(`/api/refunds/${refund.id}/${action}/`, {
        method: action === 'review' ? 'PATCH' : 'POST',
        data: action === 'review' ? { ...values, revision } : { revision: refund.review_revision },
      })
      setDraft(null)
      onUpdate(result)
    } catch (failure) {
      setError(failure.message)
      onUpdate()
    } finally {
      setBusy(false)
    }
  }

  return (
    <article className="panel case-panel" aria-labelledby="case-heading">
      <div className="case-heading">
        <div>
          <span className="case-id">Case {refund.id.slice(0, 8)}</span>
          <h2 id="case-heading">{refund.order_number ? `Order #${refund.order_number}` : 'Refund request'}</h2>
          <time dateTime={refund.created_at}><Clock3 size={14} /> {dateTime(refund.created_at)}</time>
        </div>
        <span aria-live="polite"><Status refund={refund} /></span>
      </div>

      <div className="case-content">
        <div className="comparison">
          <section className="evidence customer">
            <h3><MessageSquare size={17} /> Customer message</h3>
            <p className="verbatim" dir="auto">{refund.message}</p>
          </section>
          <section className="evidence suggestion">
            <h3><Sparkles size={17} /> Assistant suggestion</h3>
            {refund.suggestion ? (
              <>
                <dl className="suggestion-fields">
                  <div><dt>Order</dt><dd>{refund.suggestion.order_number ?? 'Unspecified'}</dd></div>
                  <div><dt>Amount</dt><dd>{money(refund.suggestion.amount)}</dd></div>
                  <div><dt>Reason</dt><dd>{reasons[refund.suggestion.reason_category]}</dd></div>
                  <div><dt>Urgency</dt><dd>{urgencies[refund.suggestion.urgency]}</dd></div>
                </dl>
                <div className="reply"><span>Draft reply</span><p dir="auto">{refund.suggestion.reply}</p></div>
                {canEdit && <button className="button subtle" disabled={busy || stale} onClick={copySuggestion}>Copy to review</button>}
              </>
            ) : (
              <p className="evidence-empty">{refund.triage_state === 'pending'
                ? 'Preparing a suggestion. You can review the request now.'
                : 'No suggestion available. Review the request manually.'}</p>
            )}
          </section>
        </div>

        <form onSubmit={(event) => { event.preventDefault(); submit('review') }}>
          <div className="review-heading">
            <h3>Agent review</h3>
            {canEdit && <p>Confirm the order and amount before approving.</p>}
          </div>
          {canEdit ? (
            <fieldset className="review-fields" disabled={busy}>
              <label>Order
                <select name="order" value={values.order} onChange={edit} required>
                  <option value="">Select an order</option>
                  {orders.map((item) => <option key={item.number} value={item.number}>#{item.number}</option>)}
                </select>
              </label>
              <label>Refund amount <span>(EGP)</span>
                <input name="amount" value={values.amount} onChange={edit} required inputMode="decimal"
                  placeholder="0.00" pattern="[0-9]{1,10}([.][0-9]{1,2})?" />
              </label>
              {order && <p className="order-balance">Paid {money(order.paid)} · Available {money(order.available)}</p>}
              <label>Reason
                <select name="reason_category" value={values.reason_category} onChange={edit}>
                  {Object.entries(reasons).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                </select>
              </label>
              <label>Urgency
                <select name="urgency" value={values.urgency} onChange={edit}>
                  {Object.entries(urgencies).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                </select>
              </label>
              <label className="review-reply">Reply draft
                <textarea name="reply" value={values.reply} onChange={edit} dir="auto" maxLength={600} rows={2} />
              </label>
            </fieldset>
          ) : (
            <dl className="locked-review">
              <div><dt>Amount</dt><dd>{money(refund.amount)}</dd></div>
              <div><dt>Reason</dt><dd>{reasons[refund.reason_category] || '—'}</dd></div>
              <div><dt>Urgency</dt><dd>{urgencies[refund.urgency] || '—'}</dd></div>
              {refund.reply && <div className="locked-reply"><dt>Reply draft</dt><dd dir="auto">{refund.reply}</dd></div>}
            </dl>
          )}

          {refund.approvals_required === 2 && refund.approval_count < 2 && reviewable && (
            <p className="notice warning">{refund.approval_count === 1
              ? 'A different agent must record the second approval.'
              : 'Refunds above 5,000 EGP require two different agents.'}</p>
          )}
          {stale && canEdit && <p className="notice warning" role="alert">
            Another agent updated this review. <button type="button" className="text-button" onClick={() => setDraft(null)}>Reload saved review</button>
          </p>}
          {error && <p className="notice error" role="alert">{error}</p>}
          {reviewable && (
            <div className="decision-actions">
              <button type="button" className="button reject" disabled={busy || dirty} onClick={() => submit('reject')}>Reject</button>
              <div>
                {dirty && canEdit && <button type="button" className="button subtle" disabled={busy} onClick={() => setDraft(null)}>Discard edits</button>}
                {canEdit && <button className="button" type="submit" disabled={busy || !dirty || stale}>Save review</button>}
                <button className="button primary" type="button" onClick={() => submit('approve')}
                  disabled={busy || dirty || alreadyApproved || !refund.order_number || !refund.amount}
                ><Check size={17} /> Approve</button>
              </div>
            </div>
          )}
        </form>

        {refund.approvals.length > 0 && (
          <section className="history">
            <h3>Approvals</h3>
            <ul>{refund.approvals.map((approval) => (
              <li key={approval.agent}><Check size={15} /> <span>{approval.name || approval.agent}</span>
                <time dateTime={approval.created_at}>{dateTime(approval.created_at)}</time></li>
            ))}</ul>
          </section>
        )}
        {refund.rejected_by && <p className="notice">Rejected by {refund.rejected_by}.</p>}
        {refund.payment && <PaymentNotice payment={refund.payment} />}
      </div>
    </article>
  )
}

function PaymentNotice({ payment }) {
  const attempts = `${payment.attempts} ${payment.attempts === 1 ? 'attempt' : 'attempts'}`
  if (payment.state === 'unconfirmed') {
    return <p className="notice warning">Payment outcome unconfirmed after {attempts}. The amount remains reserved for reconciliation.</p>
  }
  if (payment.state === 'declined') return <p className="notice error">The provider declined the refund.</p>
  if (payment.state === 'paid') return <p className="notice success">Paid in {attempts}. Reference <code>{payment.provider_reference}</code>.</p>
  return <p className="notice">{payment.state === 'queued' ? 'Payment queued.' : `Awaiting provider confirmation · ${attempts}`}</p>
}
