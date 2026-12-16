import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { apiFetch } from '../lib/api'
import './AssetDetails.css'

const MANUAL_STATUSES = ['AVAILABLE', 'IN_SERVICE', 'DAMAGED', 'MISSING', 'LOST', 'RETIRED']
const CUSTODY_STATUSES = ['CHECKED_OUT', 'BORROWED']

function formatStatus(status) {
  if (!status) return '—'

  return status
    .replaceAll('_', ' ')
    .toLowerCase()
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function formatDate(value) {
  if (!value) return '—'

  return new Date(value).toLocaleString('en-IN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

function formatPerson(name) {
  return name?.trim() || 'Unassigned'
}

function formatKit(asset) {
  if (!asset.kit_code) return 'Unassigned'
  return `${asset.kit_code}${asset.kit_name ? ` · ${asset.kit_name}` : ''}`
}

export default function AssetDetails() {
  const { assetId } = useParams()
  return <AssetDetail key={assetId} assetId={assetId} />
}

function AssetDetail({ assetId }) {
  const navigate = useNavigate()
  const { pimsUser } = useAuth()

  const [asset, setAsset] = useState(null)
  const [movements, setMovements] = useState([])
  const [nextMovement, setNextMovement] = useState(null)
  const [movementBusy, setMovementBusy] = useState(false)
  const [movementError, setMovementError] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [statusChanged, setStatusChanged] = useState(false)

  async function loadAsset(signal) {
    setLoading(true)
    setError('')
    setMovementError('')

    try {
      const [found, movementData] = await Promise.all([
        apiFetch(`/api/assets/${assetId}`, { signal }),
        apiFetch(`/api/assets/${assetId}/movements/page`, { signal }),
      ])

      if (signal?.aborted) return
      setAsset(found)
      setMovements(movementData.items)
      setNextMovement(movementData.next_cursor)
    } catch (err) {
      if (signal?.aborted) return
      console.error('Error loading asset:', err)
      setError(err.message || 'Unable to load asset.')
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }

  useEffect(() => {
    setStatusChanged(false)
    const controller = new AbortController()
    loadAsset(controller.signal)
    return () => controller.abort()
  }, [assetId])

  async function loadMoreMovements() {
    setMovementBusy(true)
    setMovementError('')
    try {
      const query = new URLSearchParams(nextMovement)
      const page = await apiFetch(`/api/assets/${assetId}/movements/page?${query}`)
      setMovements((items) => [...items, ...page.items])
      setNextMovement(page.next_cursor)
    } catch (err) {
      setMovementError(err.message)
    } finally {
      setMovementBusy(false)
    }
  }

  if (loading) {
    return (
      <div className="asset-detail-page">
        <div className="asset-detail-state">Loading asset...</div>
      </div>
    )
  }

  if (error || !asset) {
    return (
      <div className="asset-detail-page">
        <button
          type="button"
          className="asset-detail-back"
          onClick={() => navigate('/assets')}
        >
          ← Back to assets
        </button>

        <div className="asset-detail-state asset-detail-error">
          <strong>Unable to load asset</strong>
          <span>{error || 'Asset not found.'}</span>
          <button type="button" onClick={() => loadAsset()}>
            Try again
          </button>
        </div>
      </div>
    )
  }

  const canChangeStatus = pimsUser?.system_role === 'ADMIN' ||
    (pimsUser?.system_role === 'MANAGER' && asset.responsible_person_id === pimsUser.person_id)

  return (
    <div className="asset-detail-page">
      <button
        type="button"
        className="asset-detail-back"
        onClick={() => navigate('/assets')}
      >
        ← Back to assets
      </button>

      <header className="asset-detail-header">
        <div>
          <p className="asset-detail-eyebrow">INVENTORY / ASSET</p>
          <h1>{asset.name || asset.asset_code}</h1>
          <p className="asset-detail-subtitle">
            {asset.asset_code}
            {asset.make || asset.model
              ? ` · ${[asset.make, asset.model].filter(Boolean).join(' ')}`
              : ''}
          </p>
        </div>

        <span
          className={`asset-detail-status status-${asset.status?.toLowerCase()}`}
        >
          {formatStatus(asset.status)}
        </span>
      </header>

      <section className="asset-detail-grid">
        <div className="asset-detail-card">
          <span>Asset code</span>
          <strong>{asset.asset_code}</strong>
        </div>

        <div className="asset-detail-card">
          <span>Type</span>
          <strong>{asset.asset_type || '—'}</strong>
        </div>

        <div className="asset-detail-card">
          <span>Serial number</span>
          <strong>{asset.serial_number || '—'}</strong>
        </div>

        <div className="asset-detail-card">
          <span>Team</span>
          <strong>
            {asset.team_code
              ? `${asset.team_code}${asset.team_name ? ` · ${asset.team_name}` : ''}`
              : '—'}
          </strong>
        </div>

        <div className="asset-detail-card">
          <span>Kit</span>
          <strong>{formatKit(asset)}</strong>
        </div>

        <div className="asset-detail-card">
          <span>Responsible person</span>
          <strong>{formatPerson(asset.responsible_person_name)}</strong>
        </div>

        <div className="asset-detail-card">
          <span>Current possession</span>
          <strong>{formatPerson(asset.current_possession_name)}</strong>
        </div>

        <div className="asset-detail-card">
          <span>Last updated</span>
          <strong>{formatDate(asset.updated_at)}</strong>
        </div>
      </section>

      {canChangeStatus && (
        <section className="asset-detail-section" aria-labelledby="asset-status-heading">
          <div className="asset-detail-section-heading">
            <h2 id="asset-status-heading">Change asset status</h2>
          </div>
          {statusChanged && (
            <p className="asset-status-feedback" role="status">
              Status updated to {formatStatus(asset.status)}.
            </p>
          )}
          {CUSTODY_STATUSES.includes(asset.status) ? (
            <p className="asset-detail-notes">Return this asset before changing its status.</p>
          ) : (
            <AssetStatusForm
              key={asset.asset_id}
              asset={asset}
              onSave={async () => {
                setStatusChanged(true)
                await loadAsset()
              }}
            />
          )}
        </section>
      )}

      {asset.notes && (
        <section className="asset-detail-section">
          <div className="asset-detail-section-heading">
            <div>
              <p className="asset-detail-eyebrow">Notes</p>
              <h2>Asset notes</h2>
            </div>
          </div>
          <div className="asset-detail-notes">
            {asset.notes}
          </div>
        </section>
      )}

      <section className="asset-detail-section">
        <div className="asset-detail-section-heading">
          <div>
            <p className="asset-detail-eyebrow">History</p>
            <h2>Movement history</h2>
          </div>
          <span>{movements.length} shown</span>
        </div>

        {movements.length === 0 ? (
          <div className="asset-detail-empty">
            No movement history has been recorded for this asset.
          </div>
        ) : (
          <div className="asset-movement-list">
            {movements.map((movement) => (
              <div
                className="asset-movement-row"
                key={movement.movement_id}
              >
                <div>
                  <strong>{formatStatus(movement.movement_type)}</strong>
                  <span>{formatDate(movement.created_at)}</span>
                </div>

                <div className="asset-movement-transition">
                  <span>
                    {formatStatus(movement.from_status)}
                  </span>
                  <span>→</span>
                  <strong>
                    {formatStatus(movement.to_status)}
                  </strong>
                </div>

                {movement.reason && (
                  <span className="asset-movement-reason">
                    {movement.reason}
                  </span>
                )}
              </div>
            ))}
          </div>
        )}
        {movementError && <p role="alert">{movementError}</p>}
        {nextMovement && (
          <button type="button" className="request-button request-button-light"
            disabled={movementBusy} onClick={loadMoreMovements}>
            {movementBusy ? 'Loading…' : 'Show more movements'}
          </button>
        )}
      </section>

      <Link
        to={`/kits/${asset.kit_id}`}
        className="asset-detail-kit-link"
      >
        View this asset's kit →
      </Link>
    </div>
  )
}

function AssetStatusForm({ asset, onSave }) {
  const [nextStatus, setNextStatus] = useState('')
  const [reason, setReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  async function handleSubmit(event) {
    event.preventDefault()
    if (!nextStatus || saving) return

    setSaving(true)
    setError('')
    try {
      await apiFetch(`/api/assets/${asset.asset_id}/status`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ to_status: nextStatus, reason: reason.trim() || null }),
      })
      await onSave()
    } catch (err) {
      setError(err.message || 'Unable to change asset status.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="asset-status-form asset-detail-notes" onSubmit={handleSubmit}>
      <label>
        New status
        <select
          value={nextStatus}
          onChange={(event) => setNextStatus(event.target.value)}
          disabled={saving}
          required
        >
          <option value="">Select a status</option>
          {MANUAL_STATUSES.filter((status) => status !== asset.status).map((status) => (
            <option key={status} value={status}>{formatStatus(status)}</option>
          ))}
        </select>
      </label>
      <label>
        Reason (optional)
        <input
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          disabled={saving}
        />
      </label>
      <button type="submit" disabled={!nextStatus || saving}>
        {saving ? 'Saving…' : 'Save status'}
      </button>
      {error && <p className="asset-status-feedback asset-status-error" role="alert">{error}</p>}
    </form>
  )
}
