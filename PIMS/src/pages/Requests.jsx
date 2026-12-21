import PageLoading from '../components/PageLoading'
import { useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { apiFetch } from '../lib/api'
import { withRequestTimeout } from '../lib/requestTimeout'
import { useApiQuery } from '../lib/useApiQuery'
import './Requests.css'

const SUBMISSION_TIMEOUT_MS = 30000

function getAssetDisplayName(asset) {
  return asset?.name || asset?.asset_code || 'Unknown asset'
}

function getAssetReference(asset) {
  const makeAndModel = [asset?.make, asset?.model].filter(Boolean).join(' ')
  return [asset?.name && asset.asset_code, makeAndModel].filter(Boolean).join(' · ')
}

function SelectedAsset({ asset, onRemove }) {
  const name = getAssetDisplayName(asset)
  const reference = getAssetReference(asset)

  return (
    <li>
      <div>
        <strong>{name}</strong>
        {reference && <small>{reference}</small>}
      </div>
      <button
        type="button"
        className="request-link-button"
        aria-label={`Remove ${name}${reference ? ` · ${reference}` : ''}`}
        onClick={onRemove}
      >
        Remove
      </button>
    </li>
  )
}

function dateStartIso(value) {
  if (!value) return null

  return new Date(
    `${value}T00:00:00`
  ).toISOString()
}

function dateEndIso(value) {
  if (!value) return null

  return new Date(
    `${value}T23:59:59.999`
  ).toISOString()
}

export default function Requests() {
  const equipmentQuery = useApiQuery('/api/requests/equipment')
  const assets = equipmentQuery.data?.assets ?? []
  const kits = equipmentQuery.data?.kits ?? []
  const loadError = equipmentQuery.error?.message
  const { pimsUser: currentPerson } = useAuth()
  const [selectedAssets, setSelectedAssets] = useState([])
  const [selectedKitId, setSelectedKitId] = useState('')
  const [assetSearch, setAssetSearch] = useState('')
  const [assetType, setAssetType] = useState('')
  const [kitFilter, setKitFilter] = useState('')
  const [reviewing, setReviewing] = useState(false)
  const [purpose, setPurpose] = useState('')
  const [neededFrom, setNeededFrom] = useState('')
  const [neededUntil, setNeededUntil] = useState('')
  const [creating, setCreating] = useState(false)
  const lastSubmission = useRef(null)
  const [submissionUnconfirmed, setSubmissionUnconfirmed] = useState(false)
  const refreshing = equipmentQuery.isFetching
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  const availableAssets = useMemo(() => assets.filter((asset) => asset.eligible), [assets])
  const kitsById = useMemo(() => new Map(kits.map((kit) => [kit.kit_id, kit])), [kits])

  const assetsById = useMemo(
    () => new Map(assets.map((asset) => [asset.asset_id, asset])),
    [assets]
  )

  const kitAssetCounts = useMemo(() => {
    const counts = new Map()
    for (const { kit_id: kitId } of assets) {
      if (kitId) counts.set(kitId, (counts.get(kitId) ?? 0) + 1)
    }
    return counts
  }, [assets])

  const selectedByKit = new Map()
  for (const assetId of selectedAssets) {
    const kitId = assetsById.get(assetId)?.kit_id
    if (!kitId) continue
    const kitSelection = selectedByKit.get(kitId) ?? []
    kitSelection.push(assetId)
    selectedByKit.set(kitId, kitSelection)
  }

  const summarizedKits = kits.filter(({ kit_id: kitId }) =>
    (selectedByKit.get(kitId)?.length ?? 0) > 0.6 * kitAssetCounts.get(kitId)
  )
  const summarizedAssetIds = new Set(
    summarizedKits.flatMap(({ kit_id: kitId }) => selectedByKit.get(kitId))
  )

  const equipmentTypes = useMemo(
    () => [...new Set(availableAssets.map((asset) => asset.asset_type).filter(Boolean))]
      .sort((a, b) => a.localeCompare(b)),
    [availableAssets]
  )

  const filteredAvailableAssets = useMemo(() => {
    const query = assetSearch.trim().toLowerCase()

    return availableAssets.filter((asset) => {
      if (assetType && asset.asset_type !== assetType) return false
      if (kitFilter && asset.kit_id !== kitFilter) return false
      if (!query) return true

      const searchable = [
        asset.asset_code,
        asset.name,
        asset.make,
        asset.model,
        asset.serial_number,
        asset.asset_type,
        kitsById.get(asset.kit_id)?.kit_code,
        kitsById.get(asset.kit_id)?.kit_name,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()

      return searchable.includes(query)
    })
  }, [availableAssets, assetSearch, assetType, kitFilter, kitsById])

  const hasEquipmentFilters = Boolean(assetSearch || assetType || kitFilter)

  function clearEquipmentFilters() {
    setAssetSearch('')
    setAssetType('')
    setKitFilter('')
  }


  async function loadData() {
    setError('')
    await equipmentQuery.refetch({ cancelRefetch: false })
  }

  function handleKitChange(kitId) {
    setSelectedKitId(kitId)

    if (!kitId) {
      setSelectedAssets([])
      return
    }

    const kitAssetIds = availableAssets
      .filter((asset) => asset.kit_id === kitId)
      .map((asset) => asset.asset_id)

    setSelectedAssets(kitAssetIds)
  }

  function toggleAsset(assetId) {
    setSelectedAssets((current) => {
      if (current.includes(assetId)) {
        return current.filter((id) => id !== assetId)
      }

      return [...current, assetId]
    })
  }

  function clearSelectedAssets() {
    setSelectedAssets([])
  }

  async function handleCreateRequest(event) {
    event.preventDefault()
    if (creating) return
    setError('')
    setSubmissionUnconfirmed(false)
    setSuccess('')

    if (!currentPerson) {
      setError('Your person record could not be found.')
      return
    }

    if (!neededFrom || !neededUntil) {
      setError('Please provide both a start date and an end date.')
      return
    }

    if (neededUntil < neededFrom) {
      setError('The end date cannot be before the start date.')
      return
    }

    if (selectedAssets.length === 0) {
      setError('Please select at least one asset.')
      return
    }

    setCreating(true)

    const storageKey = `pending-request-submission:${currentPerson.person_id}`

    try {
      const details = {
        asset_ids: [...selectedAssets].sort(),
        requested_kit_id: selectedKitId || null,
        purpose: purpose.trim() || null,
        needed_from: dateStartIso(neededFrom),
        needed_until: dateEndIso(neededUntil),
      }
      const signature = JSON.stringify(details)
      let previous = lastSubmission.current
      try {
        previous = previous ?? JSON.parse(sessionStorage.getItem(storageKey))
      } catch {
        // An in-memory submission ID still covers retries while this form is open.
      }
      const submission = previous?.signature === signature
        ? previous
        : { signature, id: crypto.randomUUID() }
      lastSubmission.current = submission
      try {
        sessionStorage.setItem(storageKey, JSON.stringify(submission))
      } catch {
        // Storage may be unavailable in a restricted browser session.
      }

      const data = await withRequestTimeout((signal) => apiFetch('/api/requests', {
        signal,
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ...details, submission_id: submission.id }),
      }), SUBMISSION_TIMEOUT_MS)

      lastSubmission.current = null
      try {
        sessionStorage.removeItem(storageKey)
      } catch {
        // The request has already been confirmed.
      }

      setSuccess(
        `Request ${data.request_id} created successfully.`
      )

      setSelectedAssets([])
      setSelectedKitId('')
      setReviewing(false)
      setPurpose('')
      setNeededFrom('')
      setNeededUntil('')
      clearEquipmentFilters()
    } catch (err) {
      console.error('Failed to create request:', err)

      if (err.status >= 400 && err.status < 500 && err.status !== 408) {
        setError(typeof err.detail === 'string'
          ? err.detail
          : 'Your request couldn’t be submitted. Please try again.')
      } else {
        setSubmissionUnconfirmed(true)
        setError('We couldn’t confirm whether your request was submitted. Check Request History, or resend the same details to recover the original request if it was saved.')
      }
    } finally {
      setCreating(false)
    }
  }


  if (equipmentQuery.isPending) {
    return <PageLoading message="Loading request equipment…" />
  }

  return (
    <div className="requests-page my-requests-page">
      <header className="requests-header">
        <div>
          <p className="eyebrow">Asset operations</p>

          <h1>Requests</h1>

          <p className="requests-subtitle">
            Choose the equipment and dates for a new request.
          </p>
        </div>

        <div className="request-header-actions">
          <Link className="request-link-button" to="/requests/history">View request history</Link>
          <button
            type="button"
            className="request-button request-button-light"
            onClick={loadData}
            disabled={refreshing}
          >
            {refreshing ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </header>

      {(loadError || (!reviewing && error)) && (
        <div className="request-message request-message-error" role="alert">
          {loadError || error}
        </div>
      )}

      {success && (
        <div className="request-message request-message-success" role="status">
          {success}
        </div>
      )}

      <div className="request-layout">
        <section className="request-create-panel" aria-labelledby="new-request-heading">
          <div className="request-create-inner">
            <h2 id="new-request-heading">New equipment request</h2>

            <p className="request-create-copy">
              {reviewing
                ? 'Step 2 of 2 · Enter your dates and add an optional note.'
                : 'Step 1 of 2 · Pick a kit, individual equipment, or both.'}
            </p>

            <form
              className="request-form request-step-form"
              onSubmit={reviewing ? handleCreateRequest : (event) => event.preventDefault()}
            >
              {!reviewing && (
                <div className="request-equipment-step">
                  <fieldset>
                    <legend>Equipment</legend>
                    <label className="request-field">
                      <span>Add a kit</span>

                      <select
                        value={selectedKitId}
                        onChange={(event) =>
                          handleKitChange(event.target.value)
                        }
                      >
                        <option value="">No kit</option>

                        {kits.map((kit) => (
                          <option
                            key={kit.kit_id}
                            value={kit.kit_id}
                          >
                            {kit.kit_code} · {kit.kit_name}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="request-field">
                      <span>Add specific equipment</span>

                      <input
                        type="search"
                        value={assetSearch}
                        onChange={(event) =>
                          setAssetSearch(event.target.value)
                        }
                        placeholder="Search by code, name or model"
                      />
                    </label>

                    <div className="request-equipment-filters">
                      <label className="request-field">
                        <span>Equipment type</span>
                        <select value={assetType} onChange={(event) => setAssetType(event.target.value)}>
                          <option value="">All types</option>
                          {equipmentTypes.map((type) => (
                            <option key={type} value={type}>{type}</option>
                          ))}
                        </select>
                      </label>

                      <label className="request-field">
                        <span>Filter by kit</span>
                        <select value={kitFilter} onChange={(event) => setKitFilter(event.target.value)}>
                          <option value="">All kits</option>
                          {kits.map((kit) => (
                            <option key={kit.kit_id} value={kit.kit_id}>
                              {kit.kit_code} · {kit.kit_name}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>

                    <div className="request-selection-bar">
                      <span role="status">
                        {filteredAvailableAssets.length > 40
                          ? `Showing 40 of ${filteredAvailableAssets.length} matching items`
                          : `${filteredAvailableAssets.length} matching items`}
                      </span>
                      {hasEquipmentFilters && (
                        <button type="button" className="request-link-button" onClick={clearEquipmentFilters}>
                          Clear filters
                        </button>
                      )}
                    </div>

                    <div className="request-asset-picker">
                      {filteredAvailableAssets.length === 0 ? (
                        <p className="request-picker-empty">
                          {hasEquipmentFilters
                            ? 'No available equipment matches your search and filters.'
                            : 'No available equipment found.'}
                        </p>
                      ) : (
                        filteredAvailableAssets
                          .slice(0, 40)
                          .map((asset) => (
                            <label
                              key={asset.asset_id}
                              className={
                                selectedAssets.includes(asset.asset_id)
                                  ? 'request-asset-option selected'
                                  : 'request-asset-option'
                              }
                            >
                              <input
                                type="checkbox"
                                checked={selectedAssets.includes(
                                  asset.asset_id
                                )}
                                onChange={() =>
                                  toggleAsset(asset.asset_id)
                                }
                              />

                              <span>
                                <strong>{getAssetDisplayName(asset)}</strong>
                                {getAssetReference(asset) && (
                                  <small>{getAssetReference(asset)}</small>
                                )}
                              </span>
                            </label>
                          ))
                      )}
                    </div>
                  </fieldset>

                  <section className="request-selected-panel" aria-labelledby="request-selected-heading">
                    <div className="request-selected-heading">
                      <h3 id="request-selected-heading">Selected equipment</h3>
                      <span role="status">{selectedAssets.length} selected</span>
                    </div>

                    {selectedAssets.length === 0 ? (
                      <p>Choose equipment to see it here.</p>
                    ) : (
                      <>
                        <ul className="request-selected-list">
                          {summarizedKits.map((kit) => {
                            const kitSelection = selectedByKit.get(kit.kit_id)
                            const excluded = kitAssetCounts.get(kit.kit_id) - kitSelection.length

                            return (
                              <li className="request-selected-kit" key={kit.kit_id}>
                                <details>
                                  <summary>
                                    <strong>{kit.kit_name || kit.kit_code}</strong>
                                    {excluded > 0 && (
                                      <small>Minus {excluded} {excluded === 1 ? 'item' : 'items'}</small>
                                    )}
                                  </summary>
                                  <ul>
                                    {kitSelection.map((assetId) => (
                                      <SelectedAsset
                                        key={assetId}
                                        asset={assetsById.get(assetId)}
                                        onRemove={() => toggleAsset(assetId)}
                                      />
                                    ))}
                                  </ul>
                                </details>
                              </li>
                            )
                          })}
                          {selectedAssets.filter((assetId) => !summarizedAssetIds.has(assetId)).map((assetId) => (
                            <SelectedAsset
                              key={assetId}
                              asset={assetsById.get(assetId)}
                              onRemove={() => toggleAsset(assetId)}
                            />
                          ))}
                        </ul>
                        <button
                          type="button"
                          className="request-link-button"
                          onClick={clearSelectedAssets}
                        >
                          Clear selection
                        </button>
                      </>
                    )}
                  </section>

                  <div className="request-step-actions">
                    <button
                      type="button"
                      className="request-button request-button-primary"
                      disabled={selectedAssets.length === 0}
                      onClick={() => setReviewing(true)}
                    >
                      Continue to details
                    </button>
                  </div>
                </div>
              )}

              {reviewing && (
                <div className="request-review">
                  <button
                    type="button"
                    className="request-button request-button-light request-step-back"
                    onClick={() => setReviewing(false)}
                  >
                    Back to equipment
                  </button>
                  <fieldset className="request-details-panel">
                    <legend>Request details</legend>
                    <label className="request-field">
                      <span>Note (optional)</span>

                      <textarea
                        value={purpose}
                        onChange={(event) =>
                          setPurpose(event.target.value)
                        }
                        placeholder="What is this equipment needed for?"
                        rows="3"
                      />
                    </label>

                    <div className="request-date-grid">
                      <label className="request-field">
                        <span>Need from</span>

                        <input
                          type="date"
                          value={neededFrom}
                          onChange={(event) =>
                            setNeededFrom(event.target.value)
                          }
                        />
                      </label>

                      <label className="request-field">
                        <span>Return by</span>

                        <input
                          type="date"
                          value={neededUntil}
                          min={neededFrom || undefined}
                          onChange={(event) =>
                            setNeededUntil(event.target.value)
                          }
                        />
                      </label>
                    </div>

                    {error && (
                      <div className="request-message request-message-error" role="alert">
                        {error}
                        {submissionUnconfirmed && (
                          <> <Link to="/requests/history" target="_blank" rel="noopener">Open Request History in a new tab</Link></>
                        )}
                      </div>
                    )}

                    <button
                      type="submit"
                      className="request-submit"
                      disabled={
                        creating ||
                        refreshing ||
                        selectedAssets.length === 0 ||
                        !neededFrom ||
                        !neededUntil ||
                        neededUntil < neededFrom
                      }
                    >
                      {creating ? 'Sending…' : 'Send request'}
                    </button>
                  </fieldset>
                </div>
              )}
            </form>
          </div>
        </section>
      </div>
    </div>
  )
}
