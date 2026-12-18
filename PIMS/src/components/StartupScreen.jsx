import PageLoading from './PageLoading'

export default function StartupScreen({ message, onRetry }) {
  return (
    <div className="startup-screen">
      <div className="startup-card">
        <h1>PHX Inventory Management System</h1>
        {onRetry ? (
          <>
            <p role="alert">{message}</p>
            <button type="button" className="dashboard-refresh" onClick={onRetry}>Retry</button>
          </>
        ) : (
          <PageLoading message={message} compact />
        )}
      </div>
    </div>
  )
}
