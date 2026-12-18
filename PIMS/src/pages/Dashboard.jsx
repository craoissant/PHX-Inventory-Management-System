import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { apiFetch } from '../lib/api'
import { canReviewRequests } from '../lib/requestReview'
import { supabase } from '../lib/supabase'
import { loadDashboardInventory } from '../lib/dashboardInventory'

const STATUS_ORDER = [
  'AVAILABLE',
  'CHECKED_OUT',
  'BORROWED',
  'IN_SERVICE',
  'DAMAGED',
  'MISSING',
  'LOST',
  'RETIRED',
]

function formatStatus(status) {
  if (!status) return '—'

  return status
    .replaceAll('_', ' ')
    .toLowerCase()
    .replace(/\b\w/g, (char) => char.toUpperCase())
}

function formatPerson(person) {
  if (!person) return 'Unknown'

  return (
    `${person.first_name ?? ''} ${person.last_name ?? ''}`.trim() ||
    'Unknown'
  )
}

function formatDate(value) {
  if (!value) return '—'

  return new Date(value).toLocaleString('en-IN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

function getStatusClass(status) {
  if (!status) return ''

  return `dashboard-status dashboard-status-${status.toLowerCase()}`
}

function getMovementLabel(movement) {
  if (!movement?.movement_type) {
    return 'Movement'
  }

  return formatStatus(movement.movement_type)
}

function getMovementDescription(movement) {
  switch (movement.movement_type) {
    case 'HANDOVER':
      return `${formatPerson(
        movement.from_possession
      )} → ${formatPerson(
        movement.to_possession
      )}`

    case 'KIT_TRANSFER':
      return `${movement.from_kit?.kit_code || '—'} → ${
        movement.to_kit?.kit_code || '—'
      }`

    case 'STATUS_CHANGE':
      return `${formatStatus(
        movement.from_status
      )} → ${formatStatus(
        movement.to_status
      )}`

    case 'ASSIGNMENT':
      return 'Asset assignment'

    case 'NOTE':
      return movement.notes || 'Asset note'

    default:
      return 'Asset movement'
  }
}

function RequestQueue({ title, requests, count, emptyMessage }) {
  return (
    <section className="dashboard-card">
      <div className="dashboard-card-header">
        <h2>{title}</h2>
        <span className="dashboard-queue-count">{count}</span>
      </div>
      {requests.length === 0 ? (
        <p className="dashboard-empty">{emptyMessage}</p>
      ) : (
        <ul className="dashboard-request-list dashboard-queue-list">
          {requests.slice(0, 5).map((request) => (
            <li className="dashboard-request-row" key={request.request_id}>
              <div>
                <strong>{request.requester_name}</strong>
                <small>{formatDate(request.created_at)}</small>
              </div>
              <div><span>{request.purpose || 'No purpose provided'}</span></div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function DashboardRequestLinks({ reviewCount }) {
  return (
    <nav className="dashboard-request-links" aria-label="Equipment requests">
      <Link to="/requests">My Requests <span aria-hidden="true">→</span></Link>
      {reviewCount !== undefined && (
        <Link to="/approvals">
          Approvals
          {reviewCount > 0 && (
            <span className="dashboard-review-badge">
              <span className="dashboard-review-dot" aria-hidden="true" />
              {reviewCount} to review
            </span>
          )}
          <span aria-hidden="true">→</span>
        </Link>
      )}
    </nav>
  )
}

function ManagerDashboard() {
  const [summary, setSummary] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshCount, setRefreshCount] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadRequests() {
      setLoading(true)
      setError('')
      try {
        const data = await apiFetch('/api/requests/dashboard-summary', { signal: controller.signal })
        if (!controller.signal.aborted) setSummary(data)
      } catch {
        if (!controller.signal.aborted) setError('Unable to load requests. Try refreshing.')
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }

    loadRequests()
    return () => controller.abort()
  }, [refreshCount])


  return (
    <div className="dashboard-page">
      <div className="dashboard-header">
        <h1>Dashboard</h1>
        <button
          type="button"
          className="dashboard-refresh"
          disabled={loading}
          onClick={() => setRefreshCount((count) => count + 1)}
        >
          Refresh
        </button>
      </div>

      <DashboardRequestLinks reviewCount={summary?.review_count ?? 0} />

      {loading && !summary ? (
        <div className="dashboard-state" role="status">Loading requests…</div>
      ) : error ? (
        <div className="dashboard-state dashboard-error" role="alert">{error}</div>
      ) : (
        <div className="dashboard-grid">
          <RequestQueue
            title="Requests pending"
            requests={summary.pending.items}
            count={summary.pending.count}
            emptyMessage="No pending requests."
          />
          <RequestQueue
            title="Requests approved"
            requests={summary.approved.items}
            count={summary.approved.count}
            emptyMessage="No approved requests."
          />
          <p className="dashboard-subtitle dashboard-card-wide">
            Total requests: {summary.total}
          </p>
        </div>
      )}

      <div className="dashboard-inventory-section">
        <InventoryDashboard embedded refreshCount={refreshCount} />
      </div>
    </div>
  )
}

export default function Dashboard() {
  const { pimsUser } = useAuth()

  return canReviewRequests(pimsUser)
    ? <ManagerDashboard key={pimsUser.person_id} />
    : <InventoryDashboard />
}

function InventoryDashboard({ embedded = false, refreshCount = 0 }) {
  const [inventory, setInventory] = useState(null)
  const [requests, setRequests] = useState([])
  const [movements, setMovements] = useState([])

  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')

  async function loadDashboard() {
    setRefreshing(true)
    try {
      setError('')

      const [
        inventoryResult,
        requestsResult,
        movementsResult,
      ] = await Promise.all([
        loadDashboardInventory(supabase),

        embedded ? { data: [] } : supabase
          .from('requests')
          .select(`
            request_id,
            status,
            purpose,
            created_at,
            requester:people!requests_requested_by_fkey (
              person_id,
              first_name,
              last_name
            )
          `)
          .order('created_at', {
            ascending: false,
          }),

        supabase
          .from('asset_movements')
          .select(`
            movement_id, movement_type, from_status, to_status, notes, created_at,
            asset:assets!asset_movements_asset_id_fkey (asset_code, name),
            from_kit:kits!asset_movements_from_kit_id_fkey (kit_code),
            to_kit:kits!asset_movements_to_kit_id_fkey (kit_code),
            from_possession:people!asset_movements_from_possession_id_fkey (first_name, last_name),
            to_possession:people!asset_movements_to_possession_id_fkey (first_name, last_name),
            performed_by_person:people!asset_movements_performed_by_fkey (first_name, last_name)
          `)
          .order('created_at', {
            ascending: false,
          })
          .limit(10),
      ])

      if (inventoryResult.error) {
        throw inventoryResult.error
      }

      if (requestsResult.error) {
        throw requestsResult.error
      }

      if (movementsResult.error) {
        throw movementsResult.error
      }

      setInventory(inventoryResult.data)
      setRequests(requestsResult.data ?? [])
      setMovements(movementsResult.data ?? [])
    } catch (loadError) {
      console.error(
        'Error loading dashboard:',
        loadError
      )

      setError(
        loadError.message ||
          'Failed to load dashboard.'
      )
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }

  useEffect(() => {
    loadDashboard()
  }, [refreshCount, embedded])

  const totalAssets = inventory?.total_assets ?? 0
  const statusCounts = inventory?.status_counts ?? {}
  const attentionCount = ['DAMAGED', 'MISSING', 'LOST', 'IN_SERVICE']
    .reduce((count, status) => count + (statusCounts[status] ?? 0), 0)
  const phxAssets = inventory?.team_counts?.PHX ?? 0
  const mgxAssets = inventory?.team_counts?.MGX ?? 0

  const pendingRequests = requests.filter(
    (request) =>
      request.status === 'PENDING'
  )

  const approvedRequests = requests.filter(
    (request) =>
      request.status === 'APPROVED'
  )

  const activeKits = inventory?.active_kits ?? 0
  const generalKits = inventory?.general_kits ?? 0
  const individualKits = inventory?.individual_kits ?? 0

  if (loading) {
    return (
      <div className={embedded ? undefined : "dashboard-page"}>
        <div className="dashboard-state">
          Loading dashboard...
        </div>
      </div>
    )
  }

  if (error) {
    return (
      <div className={embedded ? undefined : "dashboard-page"}>
        <div className="dashboard-state dashboard-error">
          <strong>
            Unable to load dashboard
          </strong>

          <span>{error}</span>

          <button
            type="button"
            onClick={loadDashboard}
          >
            Try again
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className={embedded ? undefined : "dashboard-page"}>

      {!embedded && (
        <>
          <div className="dashboard-header">

            <div>
              <p className="dashboard-eyebrow">
                PHX INVENTORY MANAGEMENT SYSTEM
              </p>

              <h1>Dashboard</h1>

              <p className="dashboard-subtitle">
                Current inventory, operational status,
                and recent activity.
              </p>
            </div>

            <button
              type="button"
              className="dashboard-refresh"
              onClick={loadDashboard}
              disabled={refreshing}
            >
              {refreshing
                ? 'Refreshing...'
                : 'Refresh'}
            </button>

          </div>

          <DashboardRequestLinks />
        </>
      )}

      <div className="dashboard-stat-grid">

        <div className="dashboard-stat-card">
          <span>Total Assets</span>
          <strong>{totalAssets}</strong>
        </div>

        <div className="dashboard-stat-card">
          <span>Available</span>
          <strong>
            {statusCounts.AVAILABLE || 0}
          </strong>
        </div>

        <div className="dashboard-stat-card">
          <span>Checked Out</span>
          <strong>
            {statusCounts.CHECKED_OUT || 0}
          </strong>
        </div>

        <div className="dashboard-stat-card">
          <span>Borrowed</span>
          <strong>
            {statusCounts.BORROWED || 0}
          </strong>
        </div>

        <div className="dashboard-stat-card dashboard-stat-attention">
          <span>Attention</span>
          <strong>{attentionCount}</strong>
        </div>

      </div>

      <div className="dashboard-grid">

        <section className="dashboard-card">

          <div className="dashboard-card-header">

            <div>
              <p className="dashboard-card-eyebrow">
                INVENTORY
              </p>

              <h2>Status Overview</h2>
            </div>

            <Link to="/assets">
              View Assets
            </Link>

          </div>

          <div className="dashboard-status-list">

            {STATUS_ORDER.map((status) => (
              <div
                key={status}
                className="dashboard-status-row"
              >

                <span>
                  {formatStatus(status)}
                </span>

                <strong>
                  {statusCounts[status] || 0}
                </strong>

              </div>
            ))}

          </div>

        </section>

        <section className="dashboard-card">

          <div className="dashboard-card-header">

            <div>
              <p className="dashboard-card-eyebrow">
                TEAMS
              </p>

              <h2>Inventory Distribution</h2>
            </div>

            <Link to="/kits">
              View Kits
            </Link>

          </div>

          <div className="dashboard-team-list">

            <div className="dashboard-team-row">

              <div>
                <strong>PHX</strong>
                <span>Photographix</span>
              </div>

              <strong>{phxAssets}</strong>

            </div>

            <div className="dashboard-team-row">

              <div>
                <strong>MGX</strong>
                <span>Motiongraphix</span>
              </div>

              <strong>{mgxAssets}</strong>

            </div>

          </div>

          <div className="dashboard-kit-summary">

            <div>
              <span>Active Kits</span>
              <strong>{activeKits}</strong>
            </div>

            <div>
              <span>Individual</span>
              <strong>{individualKits}</strong>
            </div>

            <div>
              <span>General</span>
              <strong>{generalKits}</strong>
            </div>

          </div>

        </section>

        {!embedded && (
          <section className="dashboard-card dashboard-card-wide">

            <div className="dashboard-card-header">

              <div>
                <p className="dashboard-card-eyebrow">
                  REQUESTS
                </p>

                <h2>Request Queue</h2>
              </div>

              <Link to="/requests">
                View Requests
              </Link>

            </div>

            <div className="dashboard-request-summary">

              <div>
                <span>Pending</span>
                <strong>
                  {pendingRequests.length}
                </strong>
              </div>

              <div>
                <span>Approved</span>
                <strong>
                  {approvedRequests.length}
                </strong>
              </div>

              <div>
                <span>Total Requests</span>
                <strong>
                  {requests.length}
                </strong>
              </div>

            </div>

            {pendingRequests.length === 0 ? (
              <div className="dashboard-empty">
                No pending requests.
              </div>
            ) : (
              <div className="dashboard-request-list">

                {pendingRequests
                  .slice(0, 5)
                  .map((request) => (
                    <div
                      key={request.request_id}
                      className="dashboard-request-row"
                    >

                      <div>
                        <strong>
                          Request #
                          {request.request_id.slice(
                            0,
                            8
                          )}
                        </strong>

                        <span>
                          {formatPerson(
                            request.requester
                          )}
                        </span>
                      </div>

                      <div>
                        <span>
                          {request.purpose ||
                            'No purpose provided'}
                        </span>

                        <small>
                          {formatDate(
                            request.created_at
                          )}
                        </small>
                      </div>

                    </div>
                  ))}

              </div>
            )}

          </section>
        )}

        <section className="dashboard-card dashboard-card-wide">

          <div className="dashboard-card-header">

            <div>
              <p className="dashboard-card-eyebrow">
                ACTIVITY
              </p>

              <h2>Recent Movements</h2>
            </div>

            <Link to="/assets">
              Inventory
            </Link>

          </div>

          {movements.length === 0 ? (
            <div className="dashboard-empty">
              No asset movements recorded yet.
            </div>
          ) : (
            <div className="dashboard-movement-list">

              {movements.map((movement) => (
                <div
                  key={movement.movement_id}
                  className="dashboard-movement-row"
                >

                  <div className="dashboard-movement-main">

                    <strong>
                      {movement.asset?.asset_code ||
                        'Unknown asset'}
                    </strong>

                    <span>
                      {movement.asset?.name ||
                        'Unknown asset'}
                    </span>

                  </div>

                  <div className="dashboard-movement-action">

                    <strong>
                      {getMovementLabel(
                        movement
                      )}
                    </strong>

                    <span>
                      {getMovementDescription(
                        movement
                      )}
                    </span>

                  </div>

                  <div className="dashboard-movement-meta">

                    <span>
                      {formatPerson(
                        movement.performed_by_person
                      )}
                    </span>

                    <small>
                      {formatDate(
                        movement.created_at
                      )}
                    </small>

                  </div>

                </div>
              ))}

            </div>
          )}

        </section>

      </div>

    </div>
  )
}