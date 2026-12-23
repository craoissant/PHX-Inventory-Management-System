import WorkflowAssetGrid, { WorkflowSelection } from '../components/WorkflowAssetGrid'
import PageLoading from '../components/PageLoading'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch } from '../lib/api'
import { getRequestCheckoutItems, hasRequestCheckout } from '../lib/requestReview'
import './Requests.css'

export default function RequestCheckout({ person }) {
  const [requests, setRequests] = useState([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  async function loadRequests() {
    try {
      const data = await apiFetch('/api/requests/my-actions')
      setRequests(data.filter((request) => hasRequestCheckout(request, person.person_id)))
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadRequests()
  }, [])

  async function record(requestId, action, assetIds, pickupScope) {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const finishingPickup = action === 'checkout'
      const route = finishingPickup ? 'checkout/finish' : 'return'
      const result = await apiFetch(`/api/requests/${requestId}/${route}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(finishingPickup
          ? { asset_ids: assetIds, pickup_scope: pickupScope }
          : { asset_ids: assetIds }),
      })
      setMessage(finishingPickup
        ? `Pickup recorded. ${result.declared_asset_ids.length} taken and ${result.not_taken_asset_ids.length} not taken.`
        : 'Return sent for verification.')
      const takenOrReturned = new Set(result.declared_asset_ids)
      const notTaken = new Set(result.not_taken_asset_ids)
      setRequests((current) => current.map((request) => {
        if (request.request_id !== requestId) return request
        return {
          ...request,
          status: result.status,
          items: request.items.map((item) => {
            if (notTaken.has(item.asset_id)) return { ...item, item_status: 'NOT_TAKEN' }
            if (!takenOrReturned.has(item.asset_id)) return item
            return { ...item, item_status: finishingPickup ? 'TAKEN' : 'RETURNED' }
          }),
        }
      }).filter((request) => hasRequestCheckout(request, person.person_id)))
      await loadRequests()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function refresh() {
    setBusy(true)
    setError('')
    await loadRequests()
    setBusy(false)
  }

  return (
    <section className="request-section">
      <div className="request-section-heading">
        <h2>Equipment from my requests</h2>
        <button type="button" className="request-button request-button-light" disabled={busy || loading} onClick={refresh}>Refresh</button>
      </div>
      {error && <p className="request-message request-message-error" role="alert">{error}</p>}
      {message && <p className="request-message request-message-success" role="status">{message}</p>}
      {loading && <PageLoading message="Loading equipment…" />}
      {!loading && !error && requests.length === 0 && <p className="request-empty">No equipment to pick up or return. <Link className="request-link-button" to="/requests/history">View request history</Link></p>}
      {requests.map((request) => {
        const { pickup, returns } = getRequestCheckoutItems(request)
        return (
          <article className="request-action-card" key={request.request_id}>
            <h3>{request.purpose || 'Equipment request'} · {request.request_id.slice(0, 8)}</h3>
            {pickup.length > 0 && (
              <HandoffSelection key={`checkout:${pickup.map((item) => item.asset_id).join(',')}`}
                items={pickup} action="checkout" disabled={busy}
                onSubmit={(ids) => record(request.request_id, 'checkout', ids, pickup.map((item) => item.asset_id))} />
            )}
            {returns.length > 0 && (
              <HandoffSelection key={`return:${returns.map((item) => item.asset_id).join(',')}`}
                items={returns} action="return" disabled={busy}
                onSubmit={(ids) => record(request.request_id, 'return', ids)} />
            )}
          </article>
        )
      })}
    </section>
  )
}

function HandoffSelection({ items, action, disabled, onSubmit }) {
  const [unchecked, setUnchecked] = useState([])
  const selected = items.filter((item) => !unchecked.includes(item.asset_id))
  const pickingUp = action === 'checkout'

  function submit() {
    if (pickingUp) {
      const skipped = items.length - selected.length
      const outcome = skipped
        ? ` ${skipped} unchecked will be recorded as “Didn’t take” and cleared from this pickup. Reviewers can see this in Approvals.`
        : ''
      if (!window.confirm(`Confirm pickup of ${selected.length} of ${items.length} items?${outcome}`)) return
    }
    onSubmit(selected.map((item) => item.asset_id))
  }

  return (
    <div className="request-inline-action">
      <h4>{pickingUp ? 'Ready for pickup' : 'Checked out to you'}</h4>
      <p>{pickingUp ? 'Keep checked only what you physically took.' : 'Keep checked only what you physically returned.'}</p>
      <WorkflowSelection onSelectAll={() => setUnchecked([])}
        onClear={() => setUnchecked(items.map((item) => item.asset_id))}
        selectDisabled={disabled || selected.length === items.length}
        clearDisabled={disabled || !selected.length}>
        {selected.length} of {items.length} selected
      </WorkflowSelection>
      <WorkflowAssetGrid assets={items} renderAsset={(item) => (
          <label key={item.asset_id} className="workflow-asset-tile">
            <input type="checkbox" disabled={disabled} checked={!unchecked.includes(item.asset_id)}
              onChange={(event) => {
                const checked = event.target.checked
                setUnchecked((current) => checked
                  ? current.filter((id) => id !== item.asset_id)
                  : [...current, item.asset_id])
              }} />
            <span><strong>{item.asset_name}</strong> <small>{item.asset_code}</small></span>
          </label>
      )} />
      <button type="button" className="request-button request-button-primary"
        disabled={disabled || (!pickingUp && selected.length === 0)}
        onClick={submit}>
        {pickingUp && selected.length === 0 ? 'Confirm none taken' : `${pickingUp ? 'Confirm taken' : 'Return equipment'} (${selected.length})`}
      </button>
    </div>
  )
}
