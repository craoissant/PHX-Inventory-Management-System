import PageLoading from '../components/PageLoading'
import { Suspense } from 'react'
import { Outlet } from 'react-router-dom'
import Sidebar from '../components/Sidebar'
import Header from '../components/Header'

function AppLayout({ children }) {
  return (
    <div className="app-layout">
      <Sidebar />

      <div className="app-content">
        <Header />

        <main className="page-content">
          <Suspense fallback={<PageLoading />}>
            {children ?? <Outlet />}
          </Suspense>
        </main>
      </div>
    </div>
  )
}

export default AppLayout