import { fetchAuthSession } from 'aws-amplify/auth'
import { useEffect, useState } from 'react'
import { NavLink, Route, Routes } from 'react-router-dom'
import { Login } from './Login'
import { PlugIns } from './plug-ins/PlugIns'
import { ResearchPapers } from './ResearchPapers'
import { Watchlist } from './Watchlist'

export function App() {
  // null while checking whether the user is still signed in from last time
  const [signedIn, setSignedIn] = useState<boolean | null>(null)

  useEffect(() => {
    fetchAuthSession().then(
      (session) => setSignedIn(!!session.tokens),
      () => setSignedIn(false),
    )
  }, [])

  if (signedIn === null) return null
  if (!signedIn) return <Login onSignedIn={() => setSignedIn(true)} />

  return (
    <div className="layout">
      <nav>
        <NavLink to="/watchlist">Watchlist</NavLink>
        <NavLink to="/research-papers">Research papers</NavLink>
        <NavLink to="/plug-ins">Plug-ins</NavLink>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={null} />
          <Route path="/watchlist" element={<Watchlist />} />
          <Route path="/research-papers" element={<ResearchPapers />} />
          <Route path="/plug-ins" element={<PlugIns />} />
        </Routes>
      </main>
    </div>
  )
}
