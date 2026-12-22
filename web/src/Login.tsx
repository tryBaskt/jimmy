import { signIn } from 'aws-amplify/auth'
import { useState, type FormEvent } from 'react'

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { isSignedIn, nextStep } = await signIn({ username: email.trim(), password })
      if (isSignedIn) return onSignedIn()
      setError(`This account needs another step first: ${nextStep.signInStep}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not sign in.')
    }
    setBusy(false)
  }

  return (
    <form className="login" onSubmit={submit}>
      <h1>Jimmy</h1>
      <label>
        Email
        <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label>
        Password
        <input
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <button disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
    </form>
  )
}
