import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import AppLayout from '../layouts/AppLayout'
import PageLoading from '../components/PageLoading'
import { useAuth } from '../contexts/AuthContext'
import { apiFetch } from '../lib/api'
import { withRequestTimeout } from '../lib/requestTimeout'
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

function DashboardSectionFeedback({ error, label, onRetry }) {
  if (!error) return <PageLoading message={`Loading ${label}…`} compact />
  return (
    <div className="dashboard-state dashboard-error">
      <p role="alert">Unable to load {label}.</p>
      <button type="button" className="dashboard-refresh" onClick={onRetry}>Retry</button>
    </div>
  )
}

function ManagerDashboard({ summary, summaryError, inventoryProps }) {
  return (
    <div className="dashboard-page">
      <div className="dashboard-header">
        <h1>Dashboard</h1>
        <button
          type="button"
          className="dashboard-refresh"
          disabled={inventoryProps.refreshing}
          onClick={inventoryProps.onRefresh}
        >
          Refresh
        </button>
      </div>

      <DashboardRequestLinks reviewCount={summary?.review_count ?? 0} />

      {summary && !summaryError ? (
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
      ) : (
        <DashboardSectionFeedback error={summaryError} label="request summary" onRetry={inventoryProps.onRefresh} />
      )}

      <div className="dashboard-inventory-section">
        <InventoryDashboard embedded {...inventoryProps} />
      </div>
    </div>
  )
}

export default function Dashboard() {
  const { pimsUser } = useAuth()

  const reviewer = canReviewRequests(pimsUser)
  const [summary, setSummary] = useState(null)
  const [inventory, setInventory] = useState(null)
  const [requests, setRequests] = useState(null)
  const [movements, setMovements] = useState(null)

  const [refreshing, setRefreshing] = useState(true)
  const [errors, setErrors] = useState({})

  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20000)])

    async function loadSection(section, read, setData) {
      try {
        const result = await read()
        if (result.error) throw result.error
        if (!controller.signal.aborted) setData(result.data)
      } catch (error) {
        if (controller.signal.aborted) return
        console.error(`Error loading dashboard ${section}:`, error)
        setErrors((current) => ({ ...current, [section]: true }))
      }
    }

    const inventoryJob = loadSection('inventory', () => loadDashboardInventory(supabase, signal), setInventory)
    const requestJob = reviewer
      ? loadSection('summary', async () => ({
          data: await withRequestTimeout(
            (requestSignal) => apiFetch('/api/requests/dashboard-summary', {
              signal: AbortSignal.any([controller.signal, requestSignal]),
            }),
            20000
          ),
        }), setSummary)
      : loadSection('requests', () => supabase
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
            }).abortSignal(signal), setRequests)
    const movementsJob = loadSection('movements', () => supabase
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
            .limit(10)
            .abortSignal(signal), setMovements)

    void Promise.all([inventoryJob, requestJob, movementsJob]).then(() => {
      if (!controller.signal.aborted) setRefreshing(false)
    })
    return () => controller.abort()
  }, [attempt, reviewer])

  function refresh() {
    setErrors({})
    setRefreshing(true)
    setAttempt((count) => count + 1)
  }

  const inventoryProps = { inventory, requests, movements, errors, refreshing, onRefresh: refresh }

  return (
    <AppLayout>
      {reviewer ? (
        <ManagerDashboard summary={summary} summaryError={errors.summary} inventoryProps={inventoryProps} />
      ) : (
        <InventoryDashboard {...inventoryProps} />
      )}
    </AppLayout>
  )
}

function InventoryDashboard({ embedded = false, inventory, requests, movements, errors, refreshing, onRefresh }) {
  const totalAssets = inventory?.total_assets ?? 0
  const statusCounts = inventory?.status_counts ?? {}
  const attentionCount = ['DAMAGED', 'MISSING', 'LOST', 'IN_SERVICE']
    .reduce((count, status) => count + (statusCounts[status] ?? 0), 0)
  const phxAssets = inventory?.team_counts?.PHX ?? 0
  const mgxAssets = inventory?.team_counts?.MGX ?? 0

  const pendingRequests = (requests ?? []).filter(
    (request) =>
      request.status === 'PENDING'
  )

  const approvedRequests = (requests ?? []).filter(
    (request) =>
      request.status === 'APPROVED'
  )

  const activeKits = inventory?.active_kits ?? 0
  const generalKits = inventory?.general_kits ?? 0
  const individualKits = inventory?.individual_kits ?? 0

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
              onClick={onRefresh}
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

      {inventory && !errors.inventory ? (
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
      ) : (
        <DashboardSectionFeedback error={errors.inventory} label="inventory totals" onRetry={onRefresh} />
      )}

      <div className="dashboard-grid">

        {inventory && !errors.inventory && (
          <>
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
          </>
        )}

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

            {requests && !errors.requests ? (
              <>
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
              </>
            ) : (
              <DashboardSectionFeedback error={errors.requests} label="request queue" onRetry={onRefresh} />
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

          {!movements || errors.movements ? (
            <DashboardSectionFeedback error={errors.movements} label="recent movements" onRetry={onRefresh} />
          ) : movements.length === 0 ? (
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