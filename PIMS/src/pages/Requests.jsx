import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { apiFetch } from '../lib/api'
import './Requests.css'

function getAssetDisplayName(asset) {
  return asset?.name || asset?.asset_code || 'Unknown asset'
}

function getAssetReference(asset) {
  const makeAndModel = [asset?.make, asset?.model].filter(Boolean).join(' ')
  return [asset?.name && asset.asset_code, makeAndModel].filter(Boolean).join(' · ')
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
  const [assets, setAssets] = useState([])
  const [kits, setKits] = useState([])
  const [currentPerson, setCurrentPerson] = useState(null)
  const [selectedAssets, setSelectedAssets] = useState([])
  const [selectedKitId, setSelectedKitId] = useState('')
  const [assetSearch, setAssetSearch] = useState('')
  const [purpose, setPurpose] = useState('')
  const [neededFrom, setNeededFrom] = useState('')
  const [neededUntil, setNeededUntil] = useState('')
  const [creating, setCreating] = useState(false)
  const [refreshing, setRefreshing] = useState(true)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  const availableAssets = useMemo(() => {
    if (!currentPerson) return []

    return assets.filter(
      (asset) =>
        asset.status === 'AVAILABLE' &&
        asset.current_possession_id !== currentPerson.person_id
    )
  }, [assets, currentPerson])

  const filteredAvailableAssets = useMemo(() => {
    const query = assetSearch.trim().toLowerCase()

    if (!query) return availableAssets

    return availableAssets.filter((asset) => {
      const searchable = [
        asset.asset_code,
        asset.name,
        asset.make,
        asset.model,
        asset.serial_number,
        asset.asset_type,
        asset.kit?.kit_code,
        asset.kit?.kit_name,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()

      return searchable.includes(query)
    })
  }, [availableAssets, assetSearch])



  async function loadData() {
    setRefreshing(true)
    setError('')
    try {
      const [person, assets, kits] = await Promise.all([
        apiFetch('/api/auth/me'),
        apiFetch('/api/assets'),
        apiFetch('/api/kits'),
      ])
      setCurrentPerson(person)
      setAssets(assets)
      setKits(kits)
    } catch (error) {
      setError(error.message || 'Unable to load equipment.')
    } finally {
      setRefreshing(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  function handleKitChange(kitId) {
    setSelectedKitId(kitId)

    if (!kitId) {
      setSelectedAssets([])
      return
    }

    const kitAssetIds = assets
      .filter(
        (asset) =>
          asset.kit_id === kitId &&
          asset.status === 'AVAILABLE' &&
          asset.current_possession_id !== currentPerson?.person_id
      )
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
    setError('')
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

    try {
      const data = await apiFetch('/api/requests', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          asset_ids: selectedAssets,
          requested_kit_id: selectedKitId || null,
          purpose: purpose.trim() || null,
          needed_from: dateStartIso(neededFrom),
          needed_until: dateEndIso(neededUntil),
        }),
      })

      setSuccess(
        `Request ${data.request_id} created successfully.`
      )

      setSelectedAssets([])
      setSelectedKitId('')
      setPurpose('')
      setNeededFrom('')
      setNeededUntil('')
      setAssetSearch('')

      await loadData()
    } catch (err) {
      console.error('Failed to create request:', err)

      setError(
        err.message || 'Failed to create request.'
      )
    } finally {
      setCreating(false)
    }
  }


  return (
    <div className="requests-page my-requests-page">
      <header className="requests-header">
        <div>
          <p className="eyebrow">Equipment</p>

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

      {error && (
        <div className="request-message request-message-error" role="alert">
          {error}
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
              Pick a kit, choose individual equipment, or do both.
            </p>

            <form className="request-form" onSubmit={handleCreateRequest}>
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

                <div className="request-asset-picker">
                  {filteredAvailableAssets.length === 0 ? (
                    <p className="request-picker-empty">
                      No available equipment found.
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

                <div className="request-selection-bar">
                  <span>{selectedAssets.length} selected</span>

                  {selectedAssets.length > 0 && (
                    <button
                      type="button"
                      className="request-link-button"
                      onClick={clearSelectedAssets}
                    >
                      Clear
                    </button>
                  )}
                </div>
              </fieldset>

              <fieldset>
                <legend>Request details</legend>
                <label className="request-field">
                  <span>Note</span>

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
            </form>
          </div>
        </section>
      </div>
    </div>
  )
}
