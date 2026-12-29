import { fetchAuthSession, signOut } from 'aws-amplify/auth'
import { lazy, Suspense, useEffect, useState } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { Login } from './account/Login'
import { SignUp } from './account/SignUp'
import { saveUser } from './api'
import { FloatingJimmy } from './jimmy/FloatingJimmy'
import { Jimmy } from './jimmy/Jimmy'
import { WhatJimmyKnows } from './jimmy/WhatJimmyKnows'
import { Notes } from './notes/Notes'
import { PlugIns } from './plug-ins/PlugIns'
import { Portfolio } from './portfolios/Portfolio'
import { Portfolios } from './portfolios/Portfolios'
import { ResearchPaper } from './research-papers/ResearchPaper'
import { ResearchPapers } from './research-papers/ResearchPapers'
import { Watchlist } from './Watchlist'

// The Word editor is big, so it only loads when a note is opened
const Note = lazy(() => import('./notes/Note'))

export function App() {
  // null while checking whether the user is still signed in from last time
  const [signedIn, setSignedIn] = useState<boolean | null>(null)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const withJimmy = pathname.startsWith('/chats/') || pathname === '/what-jimmy-knows'

  useEffect(() => {
    fetchAuthSession().then(
      (session) => setSignedIn(!!session.tokens),
      () => setSignedIn(false),
    )
  }, [])

  useEffect(() => {
    // If this fails, it's tried again the next time the app opens
    if (signedIn) saveUser().catch(() => {})
  }, [signedIn])

  const logOut = async () => {
    await signOut()
    setSignedIn(false)
    navigate('/')
  }

  if (signedIn === null) return null
  if (!signedIn)
    return (
      <div className="signed-out">
        <div className="signed-out-mark">
          <img src="/mark.svg" alt="" />
        </div>
        <Routes>
          <Route path="/sign-up" element={<SignUp onSignedIn={() => setSignedIn(true)} />} />
          <Route path="*" element={<Login onSignedIn={() => setSignedIn(true)} />} />
        </Routes>
      </div>
    )

  return (
    <div className="layout">
      <nav>
        <Link className="wordmark" to="/">
          <img src="/logo.svg" alt="Jimmy" />
        </Link>
        <NavLink to="/" className={({ isActive }) => (isActive || withJimmy ? 'active' : '')}>
          Jimmy
        </NavLink>
        <NavLink to="/notes">Notes</NavLink>
        <NavLink to="/portfolios">Portfolios</NavLink>
        <NavLink to="/watchlist">Watchlist</NavLink>
        <NavLink to="/research-papers">Research papers</NavLink>
        <NavLink to="/plug-ins">Plug-ins</NavLink>
        <button className="log-out" onClick={logOut}>
          Log out
        </button>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<Jimmy />} />
          <Route path="/chats/:id" element={<Jimmy />} />
          <Route path="/what-jimmy-knows" element={<WhatJimmyKnows />} />
          <Route path="/portfolios" element={<Portfolios />} />
          <Route path="/portfolios/:id" element={<Portfolio />} />
          <Route path="/watchlist" element={<Watchlist />} />
          <Route path="/research-papers" element={<ResearchPapers />} />
          <Route path="/research-papers/:id" element={<ResearchPaper />} />
          <Route path="/notes" element={<Notes />} />
          <Route
            path="/notes/:id"
            element={
              <Suspense>
                <Note />
              </Suspense>
            }
          />
          <Route path="/plug-ins" element={<PlugIns />} />
          <Route path="/sign-up" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <FloatingJimmy hidden={pathname === '/' || pathname.startsWith('/chats/')} />
    </div>
  )
}
