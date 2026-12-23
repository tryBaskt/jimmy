import { useRef, useState } from 'react'
import { addPaper, ApiError, uploadPaper, type Paper } from '../api'

const MAX_BYTES = 25 * 1024 * 1024

interface UploadProps {
  onProblem: (problem: string) => void
  onAdded: (paper: Paper) => void
}

/** Picking a file uploads it straight away. */
export function Upload({ onProblem, onAdded }: UploadProps) {
  const input = useRef<HTMLInputElement>(null)
  const [step, setStep] = useState<'Uploading…' | 'Checking paper…' | null>(null)

  const upload = async (file: File) => {
    onProblem('')
    if (file.type !== 'application/pdf') return onProblem(`${file.name} isn't a PDF.`)
    if (file.size > MAX_BYTES) return onProblem(`${file.name} is larger than 25 MB.`)

    setStep('Uploading…')
    let uploadId
    try {
      uploadId = await uploadPaper(file)
    } catch {
      onProblem(`${file.name} didn't upload. Try again.`)
      setStep(null)
      return
    }

    setStep('Checking paper…')
    try {
      onAdded(await addPaper(uploadId, file.name))
    } catch (e) {
      const status = e instanceof ApiError ? e.status : undefined
      if (e instanceof ApiError && status === 400) onProblem(`${file.name} wasn't added. ${e.detail}`)
      else if (status === 409) onProblem(`You already added ${file.name}.`)
      else if (status === 502) onProblem(`We couldn't check ${file.name}, so it wasn't added. Try again.`)
      else onProblem(`Something went wrong. Reload the page to see if ${file.name} was added.`)
    }
    setStep(null)
  }

  return (
    <>
      <button disabled={!!step} onClick={() => input.current?.click()}>
        {step ?? 'Upload PDF'}
      </button>
      <input
        ref={input}
        type="file"
        accept="application/pdf"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0]
          // Cleared so that picking the same file again still counts as a change
          e.target.value = ''
          if (file) upload(file)
        }}
      />
    </>
  )
}
