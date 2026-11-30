import { ChevronRight, Inbox, Plus, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { request } from './api.js'
import { isClosed, money, queueDate } from './desk-data.js'
import RefundCase, { Status } from './RefundCase.jsx'
import useResource from './useResource.js'

const filters = ['All', 'Open', 'Closed']

export default function Desk({ agent, selected, onSelect, sessionError }) {
  const [filter, setFilter] = useState('All')
  const [intakeOpen, setIntakeOpen] = useState(false)
  const queue = useResource('/api/refunds/')
  const orders = useResource('/api/orders/')
  const visible = (queue.data ?? []).filter((refund) => (
    filter === 'All' || (filter === 'Closed' ? isClosed(refund) : !isClosed(refund))
  ))
  const firstVisible = visible[0]?.id
  const active = selected || firstVisible
  const detail = useResource(active ? `/api/refunds/${active}/` : null)

  useEffect(() => {
    if (!selected && firstVisible) onSelect(firstVisible)
  }, [firstVisible, onSelect, selected])

  function refresh(updated) {
    if (updated) detail.publish(updated)
    else detail.refresh()
    queue.refresh()
    orders.refresh()
  }

  function created(refund) {
    setIntakeOpen(false)
    setFilter('All')
    onSelect(refund.id)
    refresh()
  }

  const connectionError = sessionError || queue.error || orders.error || detail.error
  return (
    <main className="workspace">
      <div className="workspace-heading">
        <h1>Refund requests</h1>
        <div className="workspace-actions">
          <span className={`live ${connectionError ? 'offline' : ''}`}>
            <span aria-hidden="true" />{connectionError ? 'Connection issue' : 'Live updates'}
          </span>
          <button className="button primary" onClick={() => setIntakeOpen(true)}><Plus size={18} /> New request</button>
        </div>
      </div>
      {connectionError && <p className="notice error" role="alert">{connectionError}</p>}
      <div className="desk-layout">
        <aside className="panel queue-panel" aria-labelledby="queue-heading">
          <div className="queue-heading"><h2 id="queue-heading">Queue</h2><span className="count">{visible.length}</span></div>
          <div className="filter-tabs" role="group" aria-label="Filter requests">
            {filters.map((name) => (
              <button key={name} aria-pressed={filter === name} onClick={() => { setFilter(name); onSelect(null) }}>
                {name}
              </button>
            ))}
          </div>
          <ul className="queue-list">
            {visible.map((refund) => (
              <li key={refund.id}>
                <button className="queue-item" aria-current={active === refund.id ? 'true' : undefined}
                  onClick={() => onSelect(refund.id)}>
                  <span className="queue-meta"><Status refund={refund} /> <time dateTime={refund.created_at}>{queueDate(refund.created_at)}</time></span>
                  <span className="queue-preview" dir="auto">{refund.preview}</span>
                  <span className="queue-foot">
                    <span>{refund.order_number ? `Order #${refund.order_number}` : `Case ${refund.id.slice(0, 8)}`}</span>
                    <span>{refund.amount ? money(refund.amount) : <ChevronRight size={15} aria-hidden="true" />}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {visible.length === 0 && <p className="empty-queue">{queue.data ? 'No matching requests.' : 'Loading queue…'}</p>}
        </aside>
        {detail.data ? (
          <RefundCase key={detail.data.id} refund={detail.data} orders={orders.data ?? []} agent={agent} onUpdate={refresh} />
        ) : (
          <div className="panel empty-detail"><Inbox size={28} /><p>{active ? 'Loading request…' : 'Select a refund request.'}</p></div>
        )}
      </div>
      {intakeOpen && <IntakeDialog onClose={() => setIntakeOpen(false)} onCreate={created} />}
    </main>
  )
}

function IntakeDialog({ onClose, onCreate }) {
  const dialog = useRef(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => element.close()
  }, [])

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onCreate(await request('/api/refunds/', { method: 'POST', data: { message } }))
    } catch (failure) {
      setError(failure.message)
      setBusy(false)
    }
  }

  return (
    <dialog className="intake-dialog" ref={dialog} aria-labelledby="intake-title" onCancel={(event) => {
      event.preventDefault()
      if (!busy) onClose()
    }}>
      <div className="dialog-heading">
        <h2 id="intake-title">New refund request</h2>
        <button className="icon-button" onClick={onClose} disabled={busy} aria-label="Close dialog"><X size={21} /></button>
      </div>
      <form onSubmit={submit}>
        <label>Customer message
          <textarea value={message} onChange={(event) => setMessage(event.target.value)}
            dir="auto" required maxLength={4000} rows={5} disabled={busy} />
        </label>
        {error && <p className="notice error" role="alert">{error}</p>}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="button primary" disabled={busy || !message.trim()}>{busy ? 'Adding…' : 'Add request'}</button>
        </div>
      </form>
    </dialog>
  )
}
