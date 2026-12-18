export default function PageLoading({ message = 'Loading page…', compact = false }) {
  return (
    <div className={compact ? 'page-loading page-loading-compact' : 'page-loading'}>
      <p role="status">{message}</p>
      <progress aria-label={message} />
    </div>
  )
}
