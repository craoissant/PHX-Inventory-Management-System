import { lazy, Suspense } from 'react'
import { Navigate, Outlet, Route, Routes } from 'react-router-dom'
import { useAuth } from './contexts/AuthContext'
import AppLayout from './layouts/AppLayout'
import StartupScreen from './components/StartupScreen'
const Checkout = lazy(() => import('./pages/Checkout'))
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Assets = lazy(() => import('./pages/Assets'))
const AssetDetails = lazy(() => import('./pages/AssetDetails'))
const Kits = lazy(() => import('./pages/Kits'))
const Requests = lazy(() => import('./pages/Requests'))
const RequestHistory = lazy(() => import('./pages/RequestHistory'))
const Approval = lazy(() => import('./pages/Approval'))
const People = lazy(() => import('./pages/People'))
const Login = lazy(() => import('./pages/Login'))
const KitDetail = lazy(() => import('./pages/KitDetails'))

function ProtectedRoute() {
  const { user, loading, profileError, retryProfile } = useAuth()

  // Wait until Supabase has checked whether a session exists
  if (loading) {
    return <StartupScreen message={user ? 'Loading your profile…' : 'Checking your session…'} />
  }

  if (profileError) return <StartupScreen message="Unable to load your profile." onRetry={retryProfile} />

  // Not logged in → Login
  if (!user) {
    return <Navigate to="/login" replace />
  }

  // Logged in → allow access
  return <Outlet />
}

function LoginRoute() {
  const { user, loading } = useAuth()

  // Wait for Supabase session check
  if (loading) {
    return <StartupScreen message={user ? 'Loading your profile…' : 'Checking your session…'} />
  }

  // Already logged in → Dashboard
  if (user) {
    return <Navigate to="/dashboard" replace />
  }

  return <Login />
}

function App() {
  return (
    <Suspense fallback={<StartupScreen message="Loading page…" />}>
      <Routes>
        {/* Login */}
        <Route path="/login" element={<LoginRoute />} />

        {/* Protected application */}
        <Route element={<ProtectedRoute />}>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route element={<AppLayout />}>
          
            <Route path="/checkout" element={<Checkout />} />
            <Route path="/assets" element={<Assets />} />
            <Route path="/assets/:assetId" element={<AssetDetails />} />
            <Route path="/kits" element={<Kits />} />
            <Route path="/kits/:kitId" element={<KitDetail />} />
            <Route path="/requests" element={<Requests />} />
            <Route path="/requests/history" element={<RequestHistory />} />
            <Route path="/approvals" element={<Approval />} />
            <Route path="/people" element={<People />} />
          </Route>
        </Route>

        {/* Root */}
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
      </Routes>
    </Suspense>
  )
}

export default App