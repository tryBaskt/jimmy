import { useEffect, useState } from 'react'
import { ApiError, listEmailAccounts, scanEmail, type EmailAccount } from '../api'

// How often to look for new papers while email is being scanned
const REFRESH_MS = 3_000

/** Scans the user's email now, instead of waiting for its schedule. Hidden until they connect an account in Plug-ins. */
export function ScanEmail({ onProblem, onProgress }: { onProblem: (problem: string) => void; onProgress: () => void }) {
  const [accounts, setAccounts] = useState<EmailAccount[]>([])
  const [starting, setStarting] = useState(false)
  const scanning = accounts.some((account) => account.scan_status === 'RUNNING')

  useEffect(() => {
    listEmailAccounts().then(setAccounts, () => {})
  }, [])

  useEffect(() => {
    if (!scanning) return
    const timer = setInterval(async () => {
      const current = await listEmailAccounts().catch(() => null)
      if (!current) return
      setAccounts(current)
      onProgress()
      const isDone = !current.some((account) => account.scan_status === 'RUNNING')
      const failed = current.filter((account) => account.scan_status === 'FAILED').map((account) => account.email)
      if (isDone && failed.length) onProblem(`We couldn't finish scanning ${failed.join(', ')}. Try again.`)
    }, REFRESH_MS)
    return () => clearInterval(timer)
  }, [scanning])

  const scan = async () => {
    onProblem('')
    setStarting(true)
    try {
      await scanEmail()
      setAccounts(await listEmailAccounts())
    } catch (e) {
      onProblem(e instanceof ApiError && e.status === 409 ? String(e.detail) : "The scan didn't start. Try again.")
    }
    setStarting(false)
  }

  if (!accounts.length) return null
  return (
    <button className="secondary" disabled={starting || scanning} onClick={scan}>
      {starting || scanning ? 'Scanning email…' : 'Scan email'}
    </button>
  )
}
