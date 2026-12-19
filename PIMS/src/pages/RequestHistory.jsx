import PageLoading from '../components/PageLoading'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { apiFetch } from '../lib/api'
import { getRequestCheckoutItems } from '../lib/requestReview'
import './Requests.css'

function label(value) {
  if (value === 'NOT_TAKEN') return 'Didn’t take'
  return value.toLowerCase().replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function date(value) {
  return value ? new Date(value).toLocaleDateString('en-IN', { dateStyle: 'medium' }) : '—'
}

export default function RequestHistory() {
  const { pimsUser } = useAuth()
  const [requests, setRequests] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [nextCursor, setNextCursor] = useState(null)

  async function loadHistory(cursor = null) {
    setBusy(true)
    setError('')
    try {
      const query = cursor ? `?${new URLSearchParams(cursor)}` : ''
      const data = await apiFetch(`/api/requests/history${query}`)
      setRequests((current) => cursor ? [...current, ...data.items] : data.items)
      setNextCursor(data.next_cursor)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (pimsUser?.person_id) loadHistory()
  }, [pimsUser?.person_id])

  async function cancel(requestId) {
    if (!window.confirm('Cancel this request?')) return
    setBusy(true)
    setError('')
    try {
      await apiFetch(`/api/requests/${requestId}/cancel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      })
      await loadHistory()
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <div className="requests-page my-requests-page">
      <header className="requests-header">
        <div><h1>Request history</h1><p className="requests-subtitle">Review previous requests and item decisions.</p></div>
        <div className="request-header-actions">
          <Link className="request-link-button" to="/requests">New request</Link>
          <button className="request-button request-button-light" onClick={() => loadHistory()} disabled={busy}>Refresh</button>
        </div>
      </header>
      {error && <p className="request-message request-message-error" role="alert">{error}</p>}
      {busy && !requests && <PageLoading message="Loading request history…" />}
      {requests?.length === 0 && <p className="request-empty">You haven’t made any requests yet.</p>}
      <div className="request-list">
        {requests?.map((request) => {
          const { pickup, returns } = getRequestCheckoutItems(request)
          return (
            <details className="request-history-card" key={request.request_id}>
              <summary className="request-card-top">
                <span><strong>{request.purpose || `Equipment request · ${request.items.length} items`}</strong><br />{date(request.created_at)}</span>
                <span className={`request-status status-${request.status.toLowerCase().replaceAll('_', '-')}`}>{label(request.status)}</span>
              </summary>
              <div className="request-card-body">
                <p>{date(request.needed_from)} – {date(request.needed_until)} · Ref {request.request_id.slice(0, 8)}</p>
                <div className="request-item-list">
                  {request.items.map((item) => (
                    <div className="request-item" key={item.request_item_id}>
                      <div><strong>{item.asset_name}</strong><span>{item.asset_code} · {item.responsible_person_name?.trim() || 'General'}</span>
                        {item.decision_notes && <span>{item.decision_notes}</span>}
                      </div>
                      <span className="request-item-meta">
                        {label(item.approval_status)}{item.item_status !== 'REQUESTED' && ` · ${label(item.item_status)}`}
                      </span>
                    </div>
                  ))}
                </div>
                <div className="request-action-buttons">
                  {request.status === 'PENDING' && (
                    <button type="button" className="request-button request-button-light" disabled={busy} onClick={() => cancel(request.request_id)}>Cancel request</button>
                  )}
                  {(pickup.length > 0 || returns.length > 0) && <Link className="request-link-button" to="/checkout">Open Check Out</Link>}
                  {request.items.some((item) => item.item_status === 'MISSING') && <p>Equipment was reported missing. Contact the reviewer if it is found.</p>}
                </div>
              </div>
            </details>
          )
        })}
      </div>
      {nextCursor && <button type="button" className="request-button request-button-light" disabled={busy} onClick={() => loadHistory(nextCursor)}>Show more requests</button>}
    </div>
  )
}
