import { signUp } from 'aws-amplify/auth'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ConfirmEmail } from './ConfirmEmail'

export function SignUp({ onSignedIn }: { onSignedIn: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [isCodeSent, setIsCodeSent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await signUp({ username: email.trim(), password })
      setIsCodeSent(true)
    } catch (e) {
      setError(explain(e))
    }
    setBusy(false)
  }

  if (isCodeSent) return <ConfirmEmail email={email.trim()} password={password} onSignedIn={onSignedIn} />

  return (
    <form className="login" onSubmit={submit}>
      <h1>Create your account</h1>
      <label>
        Email
        <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label>
        Password
        <input
          type="password"
          autoComplete="new-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</button>
      <p>
        Already have an account? <Link to="/">Sign in</Link>
      </p>
    </form>
  )
}

function explain(error: unknown): string {
  switch (error instanceof Error && error.name) {
    case 'UsernameExistsException':
      return 'This email already has an account. Sign in instead.'
    case 'InvalidPasswordException':
      return 'Use at least 8 characters, with an uppercase letter, a lowercase letter, a number, and a symbol.'
    case 'CodeDeliveryFailureException':
    case 'LimitExceededException':
      return "We couldn't email your code. Try again later."
    default:
      return "Your account wasn't created. Try again."
  }
}
