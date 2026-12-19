import assert from 'node:assert/strict'
import test from 'node:test'
import { withRequestTimeout } from '../src/lib/requestTimeout.js'

test('times out and aborts a request even if the operation does not observe cancellation', async () => {
  let signal
  const pending = withRequestTimeout((requestSignal) => {
    signal = requestSignal
    return new Promise(() => {})
  }, 10)

  await assert.rejects(pending, { name: 'TimeoutError' })
  assert.equal(signal.aborted, true)
})

test('preserves the response or application failure before the deadline', async () => {
  const submitted = { request_id: 'example' }
  assert.equal(await withRequestTimeout(async () => submitted, 1000), submitted)
  const error = new Error('Request was rejected')
  await assert.rejects(withRequestTimeout(async () => { throw error }, 1000), (actual) => actual === error)
})
