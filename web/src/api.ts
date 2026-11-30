import { fetchAuthSession } from 'aws-amplify/auth'

const baseUrl = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export type RunStatus = 'queued' | 'parsing' | 'classifying' | 'enriching' | 'writing_profile' | 'succeeded' | 'failed'

export interface Run {
  id: string
  status: RunStatus
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface RunEvent {
  id: number
  status: string
  message: string
  created_at: string
}

export interface Claim {
  text: string
  evidence: string[]
}

export interface Profile {
  summary: string
  style: Claim[]
  risk: Claim[]
  behavior: Claim[]
  research_interests: {
    themes: string[]
    macro: string[]
    industries: string[]
    regions: string[]
  }
}

export interface UploadedDocument {
  id: string
  filename: string
  parser: string | null
  period_start: string | null
  period_end: string | null
  uploaded_at: string
  download_url: string
}

export interface ProfileResponse {
  profile: Profile | null
  updated_at: string | null
  documents: UploadedDocument[]
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const session = await fetchAuthSession()
  const token = session.tokens?.idToken?.toString()
  if (!token) throw new Error('Your session has expired. Sign in again.')
  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers: { ...init.headers, Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
  })
  const body = (await response.json().catch(() => ({}))) as { error?: string }
  if (!response.ok) throw new Error(body.error ?? `Request failed (${response.status}).`)
  return body as T
}

export const api = {
  profile: () => request<ProfileResponse>('/profile'),
  activeRun: () => request<{ run: Run | null }>('/runs/active'),
  run: (id: string, after: number) => request<{ run: Run; events: RunEvent[] }>(`/runs/${id}?after=${after}`),
  startRun: (documentIds: string[]) =>
    request<{ run: Run }>('/runs', { method: 'POST', body: JSON.stringify({ document_ids: documentIds }) }),

  /** Registers the file, uploads it straight to S3 with the pre-signed URL, and returns its document id. */
  async uploadDocument(file: File): Promise<string> {
    const contentType = file.type || 'application/octet-stream'
    const { document_id, upload_url, content_type } = await request<{
      document_id: string
      upload_url: string
      content_type: string
    }>('/documents', { method: 'POST', body: JSON.stringify({ filename: file.name, content_type: contentType }) })
    const put = await fetch(upload_url, { method: 'PUT', body: file, headers: { 'Content-Type': content_type } })
    if (!put.ok) throw new Error(`Uploading ${file.name} failed.`)
    return document_id
  },
}
