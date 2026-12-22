import { useEffect, useRef, useState, type MouseEvent } from 'react'
import {
  getSignInLink,
  removeEmailAccount,
  setScanFrequency,
  type EmailAccount,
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

interface Props {
  plugin: Plugin
  accounts: EmailAccount[]
  /** Whether the user has an Anthropic or OpenAI key, which reads the emails */
  hasKey: boolean
  /** The user is back from Google, and the account is being added */
  connecting: boolean
  /** Why the account wasn't added */
  connectError: string
  onChange: (accounts: EmailAccount[]) => void
  onClosed: () => void
}

export function GmailDialog({ plugin, accounts, hasKey, connecting, connectError, onChange, onClosed }: Props) {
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
    run(async () => window.location.assign(await getSignInLink()), "Google's sign-in didn't open. Try again.")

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
        await setScanFrequency(frequency)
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
    <dialog ref={dialog} className="wide" aria-labelledby="gmail-title" onClose={onClosed} onMouseDown={closeOnBackdrop}>
      <div className="gmail">
        <div className="gmail-header">
          <Logo plugin={plugin} />
          <button className="secondary" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </div>
        <h2 id="gmail-title">Gmail</h2>
        {accounts.length > 0 && (
          <ul className="accounts">
            {accounts.map((account) => (
              <li key={account.id}>
                <div>
                  {account.email}
                  {account.status === 'NEEDS_SIGN_IN' ? (
                    <small className="error">Google sign-in expired</small>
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
          className={accounts.length ? 'secondary gmail-add' : 'gmail-add'}
          disabled={busy || connecting}
          onClick={signIn}
        >
          {connecting ? 'Connecting…' : accounts.length ? 'Add Gmail account' : 'Connect Gmail'}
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
            {!hasKey && <p className="gmail-note">Scans start once you add an Anthropic or OpenAI key.</p>}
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
