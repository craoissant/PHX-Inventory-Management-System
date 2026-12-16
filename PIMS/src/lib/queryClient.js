import { QueryClient } from '@tanstack/react-query'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, retry: false },
    mutations: { retry: false },
  },
})

export function invalidateAfterWrite(path) {
  const requestWrite = path.startsWith('/api/requests')
  const assetWrite = path.startsWith('/api/assets')
  if (!requestWrite && !assetWrite) return

  const inventoryChanged = assetWrite || (requestWrite && /\/(checkout|return\/(verify|finish))$/.test(path))
  void queryClient.invalidateQueries({
    predicate: ({ queryKey: [, resource] }) =>
      resource.startsWith('/api/requests') ||
      (inventoryChanged && (resource.startsWith('/api/assets') || resource.startsWith('/api/kits'))),
  })
}
