import { useEffect, type ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { feedApi } from './api'
import { AuthProvider, useAuth } from './auth/AuthContext'
import { isAuthConfigured } from './config'
import { Feed } from './pages/Feed'
import { FeedItem } from './pages/FeedItem'
import { ForgotPassword } from './pages/ForgotPassword'
import { Login } from './pages/Login'
import { Profile } from './pages/Profile'
import { SignUp } from './pages/SignUp'
import { Upload } from './pages/Upload'

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <div className="loading">Loading…</div>
  return user ? children : <Navigate to="/login" replace />
}

/** Once per browser session after sign-in, check Gmail for new research (if Gmail is connected). */
function RefreshFeedOnSignIn() {
  const { user } = useAuth()
  useEffect(() => {
    if (!user || sessionStorage.getItem('jimmy-feed-refreshed')) return
    sessionStorage.setItem('jimmy-feed-refreshed', '1')
    feedApi
      .status()
      .then((status) => (status.connection === 'connected' && status.has_profile ? feedApi.refresh() : null))
      .catch(() => undefined)
  }, [user])
  return null
}

function GuestOnly({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <div className="loading">Loading…</div>
  return user ? <Navigate to="/" replace /> : children
}

export default function App() {
  if (!isAuthConfigured) {
    return <div className="loading">Authentication is not configured for this build.</div>
  }

  return (
    <AuthProvider>
      <RefreshFeedOnSignIn />
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<RequireAuth><Profile /></RequireAuth>} />
          <Route path="/upload" element={<RequireAuth><Upload /></RequireAuth>} />
          <Route path="/feed" element={<RequireAuth><Feed /></RequireAuth>} />
          <Route path="/feed/:id" element={<RequireAuth><FeedItem /></RequireAuth>} />
          <Route path="/login" element={<GuestOnly><Login /></GuestOnly>} />
          <Route path="/signup" element={<GuestOnly><SignUp /></GuestOnly>} />
          <Route path="/forgot-password" element={<GuestOnly><ForgotPassword /></GuestOnly>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  )
}
