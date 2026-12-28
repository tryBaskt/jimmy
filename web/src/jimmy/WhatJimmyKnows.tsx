import { useEffect, useState } from 'react'
import { listFindings, removeFinding, type Finding } from '../api'

export function WhatJimmyKnows() {
  // null while loading
  const [findings, setFindings] = useState<Finding[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [removing, setRemoving] = useState<string | null>(null)
  const [removeFailed, setRemoveFailed] = useState<string | null>(null)

  const load = () => {
    setFailed(false)
    listFindings().then(setFindings, () => setFailed(true))
  }
  useEffect(load, [])

  const remove = async (id: string) => {
    setRemoving(id)
    setRemoveFailed(null)
    try {
      await removeFinding(id)
      setFindings((current) => current!.filter((finding) => finding.id !== id))
    } catch {
      setRemoveFailed(id)
    }
    setRemoving(null)
  }

  return (
    <>
      <div className="page-header">
        <h1>What Jimmy knows</h1>
      </div>
      {failed && (
        <div className="status" role="alert">
          <p>What Jimmy knows didn't load.</p>
          <button onClick={load}>Try again</button>
        </div>
      )}
      {findings?.length === 0 && <p className="status">Nothing yet.</p>}
      <ul className="watchlist findings">
        {findings?.map(({ id, finding, seen_in }) => (
          <li key={id}>
            <div className="idea-header">
              <h2>{finding}</h2>
              <button
                className="remove"
                aria-label={`Remove ${finding}`}
                disabled={removing === id}
                onClick={() => remove(id)}
              >
                Remove
              </button>
            </div>
            <p>Seen in {LIST.format(seen_in.map(({ what, count }) => `${count} ${what}${count === 1 ? '' : 's'}`))}</p>
            {removeFailed === id && (
              <p className="error" role="alert">
                This wasn't removed. Try again.
              </p>
            )}
          </li>
        ))}
      </ul>
    </>
  )
}

const LIST = new Intl.ListFormat('en-US')
