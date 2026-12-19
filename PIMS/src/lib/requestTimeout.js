// Bound the entire operation, including work that may not observe the abort signal.
export async function withRequestTimeout(operation, timeoutMs) {
  const controller = new AbortController()
  let timer

  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => {
      const error = new DOMException('Request timed out', 'TimeoutError')
      reject(error)
      controller.abort(error)
    }, timeoutMs)
  })

  try {
    return await Promise.race([operation(controller.signal), deadline])
  } finally {
    clearTimeout(timer)
  }
}
