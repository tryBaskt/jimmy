import { useEffect, useRef, useState, type MouseEvent } from 'react'
import {
  getSignInLink,
  removeEmailAccount,
  setScanFrequency,
  type EmailAccount,
  type EmailProvider,
  type Plugin,
  type ScanFrequency,
} from '../api'
import { Logo } from './Logo'

const FREQUENCIES: Record<ScanFrequency, string> = {
  EVERY_4_HOURS: 'Every 4 hours',
  EVERY_8_HOURS: 'Every 8 hours',
  DAILY: 'Daily',
  WEEKLY: 'Weekly',
  EVERY_2_WEEKS: 'Every 2 weeks',
  MONTHLY: 'Monthly',
}

/** Where the sign-in started, since the providers all send the user back to the same page */
export const SIGN_IN_KEY = 'email-sign-in'

interface Props {
  plugin: Plugin
  provider: EmailProvider
  /** Whose sign-in it is */
  company: string
  /** Only this provider's */
  accounts: EmailAccount[]
  /** Whether the user has an Anthropic or OpenAI key, which reads the emails */
  hasKey: boolean
  /** The user is back from signing in, and the account is being added */
  connecting: boolean
  /** Why the account wasn't added */
  connectError: string
  onChange: (accounts: EmailAccount[]) => void
  onClosed: () => void
}

export function EmailDialog(props: Props) {
  const { plugin, provider, company, accounts, hasKey, connecting, connectError, onChange, onClosed } = props
  const dialog = useRef<HTMLDialogElement>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => dialog.current?.showModal(), [])
  useEffect(() => setError(connectError), [connectError])

  const run = async (request: () => Promise<void>, problem: string) => {
    setError('')
    setBusy(true)
    try {
      await request()
    } catch {
      setError(problem)
    }
    setBusy(false)
  }

  const signIn = () =>
    run(async () => {
      const link = await getSignInLink(provider)
      sessionStorage.setItem(SIGN_IN_KEY, plugin.id)
      window.location.assign(link)
    }, `${company}'s sign-in didn't open. Try again.`)

  const remove = (account: EmailAccount) =>
    run(async () => {
      await removeEmailAccount(account.id)
      onChange(accounts.filter((a) => a.id !== account.id))
    }, `${account.email} wasn't removed. Try again.`)

  const changeFrequency = (frequency: ScanFrequency) => {
    const before = accounts
    onChange(accounts.map((account) => ({ ...account, scan_frequency: frequency })))
    run(async () => {
      try {
        await setScanFrequency(provider, frequency)
      } catch (e) {
        onChange(before)
        throw e
      }
    }, "Your choice wasn't saved. Try again.")
  }

  const closeOnBackdrop = (event: MouseEvent) => {
    if (event.target === dialog.current) dialog.current?.close()
  }

  return (
    <dialog ref={dialog} className="wide" aria-labelledby="email-title" onClose={onClosed} onMouseDown={closeOnBackdrop}>
      <div className="email-dialog">
        <div className="email-dialog-header">
          <Logo plugin={plugin} />
          <button className="secondary" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </div>
        <h2 id="email-title">{plugin.name}</h2>
        {accounts.length > 0 && (
          <ul className="accounts">
            {accounts.map((account) => (
              <li key={account.id}>
                <div>
                  {account.email}
                  {account.status === 'NEEDS_SIGN_IN' ? (
                    <small className="error">{company} sign-in expired</small>
                  ) : (
                    <small>{account.last_scanned_at ? `Last scanned ${when(account.last_scanned_at)}` : 'Not scanned yet'}</small>
                  )}
                </div>
                {account.status === 'NEEDS_SIGN_IN' && (
                  <button className="secondary" disabled={busy} onClick={signIn}>
                    Sign in again
                  </button>
                )}
                <button className="remove" aria-label={`Remove ${account.email}`} disabled={busy} onClick={() => remove(account)}>
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
        <button
          className={accounts.length ? 'secondary email-dialog-add' : 'email-dialog-add'}
          disabled={busy || connecting}
          onClick={signIn}
        >
          {connecting ? 'Connecting…' : accounts.length ? `Add ${plugin.name} account` : `Connect ${plugin.name}`}
        </button>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {accounts.length > 0 && (
          <>
            <label htmlFor="scan-frequency">Scan for research papers</label>
            <select
              id="scan-frequency"
              value={accounts[0].scan_frequency}
              disabled={busy}
              onChange={(e) => changeFrequency(e.target.value as ScanFrequency)}
            >
              {Object.entries(FREQUENCIES).map(([frequency, name]) => (
                <option key={frequency} value={frequency}>
                  {name}
                </option>
              ))}
            </select>
            {!hasKey && <p className="email-dialog-note">Scans start once you add an Anthropic or OpenAI key.</p>}
          </>
        )}
      </div>
    </dialog>
  )
}

/** Such as "today at 9:00 AM", or "Dec 14 at 9:00 AM" */
function when(iso: string): string {
  const date = new Date(iso)
  const time = date.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  const isToday = date.toDateString() === new Date().toDateString()
  return `${isToday ? 'today' : date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })} at ${time}`
}
