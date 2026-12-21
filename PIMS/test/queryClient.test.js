import assert from 'node:assert/strict'
import test from 'node:test'
import { invalidateAfterWrite, queryClient } from '../src/lib/queryClient.js'

const key = (path, user = 'person-one') => [user, path]
const seed = (paths) => paths.forEach((path) => queryClient.setQueryData(key(path), {}))
const invalidated = (path) => queryClient.getQueryState(key(path)).isInvalidated

test('deduplicates a shared read and isolates two account keys', async () => {
  let calls = 0
  const options = { queryKey: key('/api/kits'), queryFn: async () => ++calls }
  assert.deepEqual(await Promise.all([
    queryClient.fetchQuery(options), queryClient.fetchQuery(options),
  ]), [1, 1])
  assert.equal(queryClient.getQueryData(key('/api/kits', 'person-two')), undefined)
  queryClient.clear()
  assert.equal(queryClient.getQueryData(options.queryKey), undefined)
})

test('approval refreshes request reads and return verification also refreshes inventory', () => {
  seed(['/api/assets', '/api/assets/123', '/api/kits', '/api/requests/action-summary'])
  invalidateAfterWrite('/api/requests/id/items/finish')
  assert.equal(invalidated('/api/requests/action-summary'), true)
  assert.equal(invalidated('/api/assets'), false)
  invalidateAfterWrite('/api/requests/id/return/finish')
  assert.equal(invalidated('/api/assets'), true)
  assert.equal(invalidated('/api/assets/123'), true)
  assert.equal(invalidated('/api/kits'), true)
  queryClient.clear()
})

test('atomic declaration keeps inventory cache until custody changes', () => {
  seed(['/api/assets', '/api/requests/action-summary'])
  invalidateAfterWrite('/api/requests/id/return')
  assert.equal(invalidated('/api/assets'), false)
  assert.equal(invalidated('/api/requests/action-summary'), true)
  invalidateAfterWrite('/api/assets/direct-return')
  assert.equal(invalidated('/api/assets'), true)
  queryClient.clear()
})

test('request picker refreshes after pickup or custody changes', () => {
  const picker = '/api/requests/equipment'
  seed([picker, '/api/assets'])
  invalidateAfterWrite('/api/requests')
  assert.equal(invalidated(picker), false)
  invalidateAfterWrite('/api/requests/id/checkout/finish')
  assert.equal(invalidated(picker), true)
  assert.equal(invalidated('/api/assets'), true)
  queryClient.clear()
})
