import PageLoading from '../components/PageLoading'
import { useEffect, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { apiFetch } from '../lib/api'
import {
  canDecideItem as canReviewItem,
  canReviewRequests,
  getApprovalQueues,
  getVerifiableReturnItems as getReturnItems,
} from '../lib/requestReview'
import './Requests.css'

function formatStatus(status) {
  if (!status) return 'Unknown'

  return status
    .toLowerCase()
    .split('_')
    .map(
      (word) =>
        word.charAt(0).toUpperCase() + word.slice(1)
    )
    .join(' ')
}

function getStatusClass(status) {
  if (!status) return ''

  return `status-${status
    .toLowerCase()
    .replace(/_/g, '-')}`
}

function getAssetDisplayName(item) {
  return [item.asset_code, item.asset_name].filter(Boolean).join(' · ') || 'Unknown asset'
}


export default function Approval() {
  const { pimsUser } = useAuth()
  if (!canReviewRequests(pimsUser)) return <Navigate to="/requests" replace />
  return <ApprovalWorkspace key={pimsUser.person_id} currentPerson={pimsUser} />
}

function ApprovalWorkspace({ currentPerson }) {
  const [requests, setRequests] = useState([])
  const [pickupOutcomes, setPickupOutcomes] = useState([])
  const [pickupOutcomeError, setPickupOutcomeError] = useState(false)
  const [bulkDecisionSelections, setBulkDecisionSelections] = useState({})
  const [bulkDecisionNotes, setBulkDecisionNotes] = useState({})
  const [verifyReturnSelections, setVerifyReturnSelections] = useState({})
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [actionRequestId, setActionRequestId] = useState(null)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  async function loadData() {
    setRefreshing(true)
    setError('')
    try {
      const outcomes = apiFetch('/api/requests/pickup-outcomes')
        .then((data) => { setPickupOutcomes(data); setPickupOutcomeError(false) })
        .catch(() => setPickupOutcomeError(true))
      try {
        setRequests(await apiFetch('/api/requests/review-queue'))
      } finally {
        await outcomes
      }
      setBulkDecisionSelections({})
      setVerifyReturnSelections({})
    } catch (err) {
      setError(err.message || 'Unable to load approvals.')
    } finally {
      setRefreshing(false)
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  function canDecideItem(request, item) {
    return canReviewItem(currentPerson, request, item)
  }

  function getVerifiableReturnItems(request) {
    return getReturnItems(currentPerson, request)
  }

  function clearMessages() {
    setError('')
    setSuccess('')
  }

  function getBulkDecisionItems(request) {
    return (request.items || []).filter(
      (item) => canDecideItem(request, item)
    )
  }

  function toggleBulkDecisionItem(requestId, requestItemId) {
    setBulkDecisionSelections((current) => {
      const existing = current[requestId] || []

      return {
        ...current,
        [requestId]: existing.includes(requestItemId)
          ? existing.filter((id) => id !== requestItemId)
          : [...existing, requestItemId],
      }
    })
  }

  function toggleAllDecisionItems(requestId, request) {
    const eligibleIds = getBulkDecisionItems(request).map(
      (item) => item.request_item_id
    )

    const selected = bulkDecisionSelections[requestId] || []

    const allSelected =
      eligibleIds.length > 0 &&
      eligibleIds.every((id) => selected.includes(id))

    setBulkDecisionSelections((current) => ({
      ...current,
      [requestId]: allSelected ? [] : eligibleIds,
    }))
  }

  function toggleVerifyReturnAsset(requestId, assetId, defaultAssetIds) {
    setVerifyReturnSelections((current) => {
      const existing = current[requestId] ?? defaultAssetIds

      return {
        ...current,
        [requestId]: existing.includes(assetId)
          ? existing.filter((id) => id !== assetId)
          : [...existing, assetId],
      }
    })
  }

  async function finishReview(requestId, path, payload, confirmation, describeResult) {
    if (actionRequestId !== null || refreshing || !window.confirm(confirmation)) return
    clearMessages()
    setActionRequestId(requestId)
    try {
      const result = await apiFetch(`/api/requests/${requestId}/${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      setSuccess(describeResult(result))
      setBulkDecisionNotes((current) => {
        const next = { ...current }
        delete next[requestId]
        return next
      })
      await loadData()
    } catch (err) {
      setError(err.message || 'Unable to finish the review.')
    } finally {
      setActionRequestId(null)
    }
  }

  function handleFinishDecision(request, eligible, selected) {
    const scope = eligible.map((item) => item.request_item_id)
    return finishReview(request.request_id, 'items/finish', {
      decision: 'APPROVED',
      request_item_id: selected,
      finish_scope: scope,
      notes: bulkDecisionNotes[request.request_id]?.trim() || null,
    }, `Finish decision? Approve ${selected.length} checked and deny ${scope.length - selected.length} unchecked.`,
    (result) => `Decision saved. ${result.items_approved} approved and ${result.items_rejected} denied.`)
  }

  function handleVerifyReturn(request, eligible, selected) {
    const missingCount = eligible.filter((item) =>
      item.item_status === 'RETURNED' && !selected.includes(item.asset_id)
    ).length
    return finishReview(request.request_id, 'return/finish', {
      asset_ids: selected,
      finish_scope: eligible.map((item) => item.asset_id),
    }, `Finish return review? Verify ${selected.length} received and mark ${missingCount} newly missing.`,
    (result) => `Return review saved. ${result.verified_asset_ids.length} verified and ${result.missing_asset_ids.length} marked missing.`)
  }

  const { pending: approvalRequests, returns: returnRequests } =
    getApprovalQueues(currentPerson, requests)

  return (
    <div className="requests-page">
      <header className="requests-header">
        <div>
          <h1>Approvals</h1>
          <p className="requests-subtitle">Review equipment requests and verify returns.</p>
        </div>
        <button
          type="button"
          className="request-button request-button-light"
          onClick={loadData}
          disabled={refreshing || actionRequestId !== null}
        >
          {refreshing ? 'Refreshing…' : 'Refresh'}
        </button>
      </header>
      <Link className="request-link-button" to="/requests">Go to Requests</Link>
      {error && <div className="request-message request-message-error" role="alert">{error}</div>}
      {success && <div className="request-message request-message-success" role="status">{success}</div>}
      {loading && <PageLoading message="Loading approvals…" />}
      {(!loading && (!error || requests.length > 0)) && (
        <div className="approval-queues">
          <section className="request-section" aria-labelledby="approval-requests-heading">
            <div className="request-section-heading">
              <h2 id="approval-requests-heading">Requests to review ({approvalRequests.length})</h2>
            </div>
            {approvalRequests.length === 0 && <p className="request-empty">No requests need your decision.</p>}
            {approvalRequests.map((request) => {
              const eligible = getBulkDecisionItems(request)
              const selected =
                bulkDecisionSelections[request.request_id] || []
              const busy = refreshing || actionRequestId !== null

              const allSelected =
                eligible.length > 0 &&
                eligible.every((item) =>
                  selected.includes(item.request_item_id)
                )

              return (
                <article
                  key={request.request_id}
                  className="request-action-card"
                >
                  <div className="request-action-card-main">
                    <div>
                      <span className="request-status status-pending">
                        Approval needed
                      </span>

                      <h3>
                        {request.requester_name} requested
                        equipment
                      </h3>

                      <p>
                        {eligible.length} actionable{' '}
                        {eligible.length === 1 ? 'item' : 'items'}{' '}
                        require your decision.
                      </p>
                    </div>
                  </div>

                  {request.purpose && <p className="approval-purpose">{request.purpose}</p>}

                  <p className="requests-subtitle">
                    Select what you want to approve. Finish decision approves checked items and denies unchecked items in your review.
                  </p>

                  <div className="request-selection-bar">
                    <span>
                      {selected.length} of {eligible.length} selected
                    </span>

                    <button
                      type="button"
                      className="request-link-button"
                      onClick={() =>
                        toggleAllDecisionItems(
                          request.request_id,
                          request
                        )
                      }
                      disabled={busy}
                    >
                      {allSelected ? 'Clear selection' : 'Select all'}
                    </button>
                  </div>

                  <div className="request-item-list">
                    {request.items.map((item) => {
                      const actionable =
                        canDecideItem(request, item)

                      const selectedItem =
                        selected.includes(item.request_item_id)

                      return (
                        <div
                          key={item.request_item_id}
                          className="request-item"
                        >
                          <div>
                            {actionable ? (
                              <label className="request-check-item">
                                <input
                                  type="checkbox"
                                  checked={selectedItem}
                                  onChange={() =>
                                    toggleBulkDecisionItem(
                                      request.request_id,
                                      item.request_item_id
                                    )
                                  }
                                  disabled={busy}
                                />

                                <span>
                                  <strong>
                                    {getAssetDisplayName(item)}
                                  </strong>

                                  <small>
                                    {item.responsible_person_name ||
                                      (item.responsible_person_id ? 'Unknown' : 'General')}
                                  </small>
                                </span>
                              </label>
                            ) : (
                              <div>
                                <strong>
                                  {getAssetDisplayName(item)}
                                </strong>

                                <span>
                                  {item.responsible_person_name ||
                                    (item.responsible_person_id ? 'Unknown' : 'General')}
                                </span>
                              </div>
                            )}
                          </div>

                          <span
                            className={`request-status ${getStatusClass(
                              item.approval_status
                            )}`}
                          >
                            {formatStatus(item.approval_status)}
                          </span>
                        </div>
                      )
                    })}
                  </div>

                  <label className="approval-notes">
                    Decision notes (optional)
                    <textarea
                      rows={2}
                      value={bulkDecisionNotes[request.request_id] || ''}
                      disabled={busy}
                      onChange={(event) => setBulkDecisionNotes({
                        ...bulkDecisionNotes,
                        [request.request_id]: event.target.value,
                      })}
                    />
                  </label>

                  <div className="request-action-buttons">
                    <button
                      type="button"
                      className="request-button request-button-primary"
                      disabled={busy}
                      onClick={() => handleFinishDecision(request, eligible, selected)}
                    >
                      {actionRequestId === request.request_id ? 'Saving…' : 'Finish decision'}
                    </button>
                  </div>
                </article>
              )
            })}
          </section>
          <section className="request-section" aria-labelledby="approval-returns-heading">
            <div className="request-section-heading">
              <h2 id="approval-returns-heading">Returns to verify ({returnRequests.length})</h2>
            </div>
            {returnRequests.length === 0 && <p className="request-empty">No returns need verification.</p>}
            {returnRequests.map((request) => {
              const busy = refreshing || actionRequestId !== null

              const verifiableItems =
                getVerifiableReturnItems(request)

              const defaultVerifyIds =
                verifiableItems.filter((item) => item.item_status === 'RETURNED').map((item) => item.asset_id)

              const selectedVerifyIds =
                verifyReturnSelections[request.request_id] ??
                defaultVerifyIds

              return (
                <article
                  key={request.request_id}
                  className="request-action-card"
                >
                  <div className="request-action-card-main">
                    <div>
                      <span className="request-status status-return-pending">
                        Return to verify
                      </span>

                      <h3>
                        {request.requester_name} returned
                        equipment
                      </h3>

                      <p>
                        Keep checked only what you physically received. Unchecked declared returns will be marked missing.
                        Check a previously missing item only after it is found and received.
                      </p>
                    </div>
                  </div>

                  <div className="request-selection-bar">
                    <span>
                      {selectedVerifyIds.length} of{' '}
                      {verifiableItems.length} selected
                    </span>
                  </div>

                  <div className="request-check-list">
                    {verifiableItems.map((item) => (
                      <label key={item.request_item_id}>
                        <input
                          type="checkbox"
                          checked={selectedVerifyIds.includes(
                            item.asset_id
                          )}
                          onChange={() =>
                            toggleVerifyReturnAsset(
                              request.request_id,
                              item.asset_id,
                              defaultVerifyIds
                            )
                          }
                          disabled={busy}
                        />

                        <span>
                          {getAssetDisplayName(item)}{item.item_status === 'MISSING' && ' · Previously marked missing'}
                        </span>
                      </label>
                    ))}
                  </div>

                  <div className="request-action-buttons">
                    <button
                      type="button"
                      className="request-button request-button-primary"
                      disabled={
                        busy || (selectedVerifyIds.length === 0 && defaultVerifyIds.length === 0)
                      }
                      onClick={() =>
                        handleVerifyReturn(request, verifiableItems, selectedVerifyIds)
                      }
                    >
                      {actionRequestId === request.request_id
                        ? 'Verifying…'
                        : 'Finish return review'}
                    </button>
                  </div>
                </article>
              )
            })}
          </section>
          {(pickupOutcomes.length > 0 || pickupOutcomeError) && (
            <section className="request-section" aria-labelledby="pickup-outcomes-heading">
              <div className="request-section-heading">
                <h2 id="pickup-outcomes-heading">Recently not taken</h2>
              </div>
              {pickupOutcomeError && <p role="status">Pickup updates are unavailable. Use Refresh to try again.</p>}
              <ul className="request-selected-list">
                {pickupOutcomes.map((item) => (
                  <li key={`${item.request_id}:${item.asset_code}`}>
                    <div>
                      <strong>{getAssetDisplayName(item)}</strong>
                      <small>{item.requester_name} · Ref {item.request_id.slice(0, 8)}</small>
                    </div>
                    <time dateTime={item.recorded_at}>{new Date(item.recorded_at).toLocaleDateString()}</time>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </div>
  )
}
