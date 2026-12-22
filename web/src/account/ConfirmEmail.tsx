import { confirmSignUp, resendSignUpCode, signIn } from 'aws-amplify/auth'
import { useState, type FormEvent } from 'react'

interface Props {
  email: string
  password: string
  onSignedIn: () => void
}

/** The last step of signing up: the user enters the code Cognito emailed them, and is signed in. */
export function ConfirmEmail({ email, password, onSignedIn }: Props) {
  const [code, setCode] = useState('')
  const [isConfirmed, setIsConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setMessage('')
    setError('')
    try {
      await work()
    } catch (e) {
      setError(explain(e))
    }
    setBusy(false)
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    run(async () => {
      // A code only works once, so if just the sign-in failed, the next try skips it
      if (!isConfirmed) await confirmSignUp({ username: email, confirmationCode: code.trim() })
      setIsConfirmed(true)
      await signIn({ username: email, password })
      onSignedIn()
    })
  }

  const resend = () =>
    run(async () => {
      await resendSignUpCode({ username: email })
      setMessage('We sent a new code.')
    })

  return (
    <form className="login" onSubmit={submit}>
      <h1>Check your email</h1>
      <label>
        Code sent to {email}
        <input
          inputMode="numeric"
          autoComplete="one-time-code"
          autoFocus
          required
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
      </label>
      {message && <p role="status">{message}</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button disabled={busy}>Confirm</button>
      <button type="button" className="secondary" disabled={busy || isConfirmed} onClick={resend}>
        Send a new code
      </button>
    </form>
  )
}

function explain(error: unknown): string {
  switch (error instanceof Error && error.name) {
    case 'CodeMismatchException':
      return "That code isn't right."
    case 'ExpiredCodeException':
      return 'That code has expired. Send a new one.'
    case 'CodeDeliveryFailureException':
      return "We couldn't email your code. Try again later."
    case 'LimitExceededException':
    case 'TooManyFailedAttemptsException':
    case 'TooManyRequestsException':
      return 'Too many tries. Wait a while, then try again.'
    default:
      return 'Something went wrong. Try again.'
  }
}
