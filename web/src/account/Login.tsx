import { resendSignUpCode, signIn } from 'aws-amplify/auth'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ConfirmEmail } from './ConfirmEmail'

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [isUnconfirmed, setIsUnconfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { isSignedIn, nextStep } = await signIn({ username: email.trim(), password })
      if (isSignedIn) return onSignedIn()
      if (nextStep.signInStep === 'CONFIRM_SIGN_UP') {
        // They left before entering their code, and it may have expired. The next page can send another if this fails.
        await resendSignUpCode({ username: email.trim() }).catch(() => {})
        return setIsUnconfirmed(true)
      }
      setError(`This account needs another step first: ${nextStep.signInStep}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not sign in.')
    }
    setBusy(false)
  }

  if (isUnconfirmed) return <ConfirmEmail email={email.trim()} password={password} onSignedIn={onSignedIn} />

  return (
    <form className="login" onSubmit={submit}>
      <h1>
        <img src="/logo.svg" alt="Jimmy" />
      </h1>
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
      <p>
        New to Jimmy? <Link to="/sign-up">Create an account</Link>
      </p>
    </form>
  )
}
