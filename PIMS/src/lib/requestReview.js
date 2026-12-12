export function canReviewRequests(person) {
  return ['MANAGER', 'ADMIN', 'DEVELOPER'].includes(person?.system_role)
}

export function canDecideItem(person, request, item) {
  return canReviewRequests(person) &&
    request.requested_by !== person.person_id &&
    request.status === 'PENDING' &&
    item.approval_status === 'PENDING' &&
    (person.system_role !== 'MANAGER' || item.responsible_person_id === person.person_id)
}

export function getVerifiableReturnItems(person, request) {
  if (!canReviewRequests(person) || request.requested_by === person.person_id ||
      request.status !== 'RETURN_PENDING') return []

  return request.items.filter((item) =>
    ['RETURNED', 'MISSING'].includes(item.item_status) &&
    item.approval_status === 'APPROVED' &&
    (person.system_role !== 'MANAGER' ||
      item.responsible_person_id === person.person_id ||
      item.is_general_kit)
  )
}

export function getApprovalQueues(person, requests) {
  return {
    pending: requests.filter((request) =>
      request.items.some((item) => canDecideItem(person, request, item))
    ),
    returns: requests.filter((request) => getVerifiableReturnItems(person, request).length > 0),
  }
}

export function getRequestCheckoutItems(request) {
  const pickup = ['APPROVED', 'CHECKED_OUT', 'RETURN_PENDING'].includes(request.status)
    ? request.items.filter((item) => item.approval_status === 'APPROVED' && item.item_status === 'REQUESTED')
    : []
  const returns = ['CHECKED_OUT', 'RETURN_PENDING'].includes(request.status)
    ? request.items.filter((item) => item.approval_status === 'APPROVED' && item.item_status === 'TAKEN')
    : []

  return { pickup, returns }
}

export function hasRequestCheckout(request, personId) {
  if (request.requested_by !== personId) return false
  const { pickup, returns } = getRequestCheckoutItems(request)
  return pickup.length > 0 || returns.length > 0
}
