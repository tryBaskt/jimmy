import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { addStatement, ApiError, uploadStatement, type PortfolioDetails } from '../api'

const MAX_BYTES = 25 * 1024 * 1024

/** The portfolio's name, with the button beside it and any problems below. Picking files uploads them straight away. */
export function UploadStatements({ portfolio, onAdded }: { portfolio: PortfolioDetails; onAdded: () => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)
  const [needsKey, setNeedsKey] = useState(false)
  const [problems, setProblems] = useState<string[]>([])

  const upload = async (files: File[]) => {
    const found: string[] = []
    setUploading(true)
    setNeedsKey(false)
    setProblems([])

    // They're all uploaded before any is added, so that the API has them all when it picks the oldest month to start with
    const uploaded: { id: string; name: string }[] = []
    for (const file of files) {
      if (file.type !== 'application/pdf') found.push(`${file.name} isn't a PDF.`)
      else if (file.size > MAX_BYTES) found.push(`${file.name} is larger than 25 MB.`)
      else
        try {
          uploaded.push({ id: await uploadStatement(portfolio.id, file), name: file.name })
        } catch (e) {
          if (e instanceof ApiError && e.status === 409) {
            setNeedsKey(true)
            break
          }
          found.push(`${file.name} didn't upload. Try again.`)
        }
    }
    for (const { id, name } of uploaded)
      try {
        await addStatement(portfolio.id, id, name)
      } catch (e) {
        const status = e instanceof ApiError ? e.status : undefined
        if (e instanceof ApiError && status === 400) found.push(`${name} wasn't added. ${e.detail}`)
        else if (status === 409) found.push(`You already added ${name}.`)
        else found.push(`Something went wrong. Reload the page to see if ${name} was added.`)
      }

    setProblems(found)
    setUploading(false)
    if (uploaded.length) onAdded()
  }

  return (
    <>
      <div className="page-header">
        <h1>{portfolio.name}</h1>
        <button disabled={uploading} onClick={() => input.current?.click()}>
          {uploading ? 'Uploading…' : 'Upload statements'}
        </button>
        <input
          ref={input}
          type="file"
          accept="application/pdf"
          multiple
          hidden
          onChange={(e) => {
            const files = [...(e.target.files ?? [])]
            // Cleared so that picking the same files again still counts as a change
            e.target.value = ''
            if (files.length) upload(files)
          }}
        />
      </div>
      {needsKey && (
        <p className="error page-problem" role="alert">
          Add an Anthropic or OpenAI key in <Link to="/plug-ins">Plug-ins</Link> first, then upload your statements.
        </p>
      )}
      {problems.length > 0 && (
        <div className="error page-problem" role="alert">
          {problems.map((problem) => (
            <p key={problem}>{problem}</p>
          ))}
        </div>
      )}
    </>
  )
}
