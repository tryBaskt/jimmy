import { fetchAuthSession } from 'aws-amplify/auth'

export interface Plugin {
  id: string
  name: string
  description: string
  logo_file: string
  background_color: string
  /** null for a plug-in that doesn't use a key */
  key_url: string | null
  /** null when the user hasn't connected it */
  key_last4: string | null
}

export type ScanFrequency = 'EVERY_4_HOURS' | 'EVERY_8_HOURS' | 'DAILY' | 'WEEKLY' | 'EVERY_2_WEEKS' | 'MONTHLY'

export interface EmailAccount {
  id: string
  email: string
  status: 'ACTIVE' | 'NEEDS_SIGN_IN'
  /** The same for all of the user's accounts */
  scan_frequency: ScanFrequency
  last_scanned_at: string | null
  /** The latest scan's */
  scan_status: 'RUNNING' | 'DONE' | 'FAILED' | null
}

export interface Model {
  id: string
  name: string
  provider: string
}

export interface LlmAccess {
  /** The LLMs the user's saved keys can use right now */
  models: Model[]
  /** Providers that no longer accept the user's key */
  rejected: string[]
  /** Providers that couldn't be asked just now */
  unavailable: string[]
}

export interface NewIdea {
  description: string
  counts: string | null
  does_not_count: string | null
  /** Checks research for this idea */
  llm_model: string
}

export interface Idea extends NewIdea {
  id: string
  name: string
}

export interface Paper {
  id: string
  file_name: string
  created_at: string
  /** How many of the user's watchlist ideas are in each state for this paper */
  checks: { pending: number; done: number; failed: number }
  /** The ideas it matches by at least 50%, best match first */
  matches: { idea_name: string; match_pct: number }[]
}

export type Direction = 'SUPPORTS' | 'CONTRADICTS' | 'MIXED'

/** How well a paper matches one watchlist idea. The result is null until the check is done. */
export interface Check {
  id: string
  idea_name: string
  status: 'PENDING' | 'DONE' | 'FAILED'
  /** 0 to 100 */
  match_pct: number | null
  direction: Direction | null
  explanation: string | null
  evidence: { quote: string; page: number }[] | null
  /** Why a failed check failed */
  error: string | null
}

// When running locally, Vite passes /api on to services/api/local.py
const API_URL = import.meta.env.VITE_API_URL ?? '/api'

// The backend is off when nobody has used it for 15 minutes, and answers 503 while it starts
const RETRY_MS = 3_000
const GIVE_UP_MS = 180_000

export class ApiError extends Error {
  constructor(
    readonly status: number,
    /** What the API said went wrong */
    readonly detail: unknown,
  ) {
    super(`The API answered ${status}`)
  }
}

async function request(
  method: string,
  path: string,
  body?: object,
  token: 'accessToken' | 'idToken' = 'accessToken',
): Promise<Response> {
  const giveUpAt = Date.now() + GIVE_UP_MS
  while (true) {
    const { tokens } = await fetchAuthSession()
    const response = await fetch(API_URL + path, {
      method,
      headers: { authorization: `Bearer ${tokens?.[token]}`, 'content-type': 'application/json' },
      body: body && JSON.stringify(body),
    })
    if (response.ok) return response
    if (response.status !== 503 || Date.now() > giveUpAt) {
      const { detail } = await response.json().catch(() => ({}))
      throw new ApiError(response.status, detail)
    }
    await new Promise((resolve) => setTimeout(resolve, RETRY_MS))
  }
}

/** Saves who is signed in. The ID token is the one that holds their email address. */
export const saveUser = async () => {
  await request('PUT', '/users/me', undefined, 'idToken')
}

export const listPlugins = async (): Promise<Plugin[]> => (await request('GET', '/plugins')).json()

/** Asks each provider what the user's keys can use, so it takes a moment. */
export const listModels = async (): Promise<LlmAccess> => (await request('GET', '/plugins/models')).json()

/** The API tests the key with the provider first, and saves it only if it works. */
export const saveKey = async (pluginId: string, key: string) => {
  await request('PUT', `/plugins/${pluginId}/key`, { api_key: key })
}

export const removeKey = async (pluginId: string) => {
  await request('DELETE', `/plugins/${pluginId}/key`)
}

export const listEmailAccounts = async (): Promise<EmailAccount[]> => (await request('GET', '/email-accounts')).json()

/** Google's sign-in page, which sends the user back to Plug-ins with a code and a state */
export const getSignInLink = async (): Promise<string> =>
  (await (await request('POST', '/email-accounts/sign-in-link', { provider: 'GMAIL' })).json()).url

export const connectEmailAccount = async (code: string, state: string) => {
  await request('POST', '/email-accounts', { code, state })
}

export const removeEmailAccount = async (id: string) => {
  await request('DELETE', `/email-accounts/${id}`)
}

/** Starts scanning all of the user's accounts now. The accounts' scan_status says when it's done. */
export const scanEmail = async () => {
  await request('POST', '/email-accounts/scan')
}

export const setScanFrequency = async (frequency: ScanFrequency) => {
  await request('PUT', '/email-accounts/scan-frequency', { provider: 'GMAIL', scan_frequency: frequency })
}

export const listIdeas = async (): Promise<Idea[]> => (await request('GET', '/watchlist')).json()

/** The API checks and names the idea first. It answers 400 with the reason if it refuses it. */
export const addIdea = async (idea: NewIdea): Promise<Idea> => (await request('POST', '/watchlist', idea)).json()

export const removeIdea = async (id: string) => {
  await request('DELETE', `/watchlist/${id}`)
}

export const listPapers = async (): Promise<Paper[]> => (await request('GET', '/research-papers')).json()

/** Sends the file straight to S3, since it can be too big for the API. Returns its upload ID. */
export const uploadPaper = async (file: File): Promise<string> => {
  const { upload_id, url, fields } = await (await request('POST', '/research-papers/upload-link')).json()
  const form = new FormData()
  for (const [name, value] of Object.entries<string>(fields)) form.append(name, value)
  // S3 ignores anything after the file
  form.append('file', file)
  const response = await fetch(url, { method: 'POST', body: form })
  if (!response.ok) throw new Error(`S3 answered ${response.status}`)
  return upload_id
}

/** The API checks that it's a research paper first. It answers 400 with the reason if it isn't. */
export const addPaper = async (uploadId: string, fileName: string): Promise<Paper> =>
  (await request('POST', '/research-papers', { upload_id: uploadId, file_name: fileName })).json()

export const listChecks = async (paperId: string): Promise<Check[]> =>
  (await request('GET', `/research-papers/${paperId}/checks`)).json()
