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
  /** How many of its checks, against portfolios and watchlist ideas, are in each state */
  checks: { pending: number; done: number; failed: number }
  /** The names of the portfolios it would interest, best fit first */
  portfolios: string[]
  /** The ideas it matches by at least 50%, best match first */
  matches: { idea_name: string; match_pct: number }[]
}

/** Where a paper came from. The link opens the email, or downloads the PDF for an hour. */
export interface PaperSource {
  type: 'EMAIL' | 'UPLOAD'
  url: string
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

/** Whether a paper would interest the person behind a portfolio. The result is null until the check is done. */
export interface PortfolioCheck {
  id: string
  portfolio_name: string
  status: 'PENDING' | 'DONE' | 'FAILED'
  /** 0 to 100 */
  score: number | null
  /** The findings in the portfolio's profile that it fits, best fit first. See portfolios/traits.ts. */
  traits: string[] | null
  explanation: string | null
  evidence: { quote: string; page: number }[] | null
  /** Why a failed check failed */
  error: string | null
}

export interface CheckResults {
  portfolios: PortfolioCheck[]
  ideas: Check[]
}

export interface PortfolioSummary {
  id: string
  name: string
  /** Such as 2026-10. null until it has a statement. */
  latest_month: string | null
}

export interface Trait {
  status: 'SHOWN' | 'INFERRED' | 'NEEDS_MORE' | 'NOT_AVAILABLE'
  finding: string
  confidence: 'HIGH' | 'MEDIUM' | 'LOW'
  /** The page is null for evidence that isn't on one page, such as a calculated number */
  evidence: { text: string; month: string; page: number | null }[]
  /** What's new since the last profile */
  change: string | null
}

export interface Decision {
  title: string
  changes: { symbol: string; name: string; before_pct: number; after_pct: number }[]
  summary: string
  sources: { headline: string; source: string; date: string; url: string | null }[]
}

export interface Statement {
  id: string
  file_name: string
  /** Opens the PDF, for an hour */
  url: string
  /** null until it's read, if the API couldn't tell */
  report_month: string | null
  status: 'PENDING' | 'DONE' | 'FAILED'
  /** Why it failed, or what doesn't add up */
  problem: string | null
  /** The statements uploaded together. Their profile is written once they've all been read. */
  upload_id: string
  upload_status: 'PENDING' | 'DONE' | 'FAILED'
  /** Why the profile wasn't written */
  upload_problem: string | null
}

export interface PortfolioDetails {
  id: string
  name: string
  /** The latest month's. null until a statement has been read. */
  profile: { month: string; summary: string; traits: Record<string, Trait> } | null
  /** Newest month first */
  decisions: { month: string; decisions: Decision[] }[]
  /** Newest month first */
  reports: Statement[]
}

// When running locally, Vite passes /api on to services/api/local.py
const API_URL = import.meta.env.VITE_API_URL ?? '/api'

// The backend is off when nobody has used it for 90 minutes, and answers 503 while it starts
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
const upload = async (linkPath: string, file: File): Promise<string> => {
  const { upload_id, url, fields } = await (await request('POST', linkPath)).json()
  const form = new FormData()
  for (const [name, value] of Object.entries<string>(fields)) form.append(name, value)
  // S3 ignores anything after the file
  form.append('file', file)
  const response = await fetch(url, { method: 'POST', body: form })
  if (!response.ok) throw new Error(`S3 answered ${response.status}`)
  return upload_id
}

export const uploadPaper = (file: File) => upload('/research-papers/upload-link', file)

/** The API checks that it's a research paper first. It answers 400 with the reason if it isn't. */
export const addPaper = async (uploadId: string, fileName: string): Promise<Paper> =>
  (await request('POST', '/research-papers', { upload_id: uploadId, file_name: fileName })).json()

export const listChecks = async (paperId: string): Promise<CheckResults> =>
  (await request('GET', `/research-papers/${paperId}/checks`)).json()

export const getPaperSource = async (paperId: string): Promise<PaperSource> =>
  (await request('GET', `/research-papers/${paperId}/source`)).json()

export const listPortfolios = async (): Promise<PortfolioSummary[]> => (await request('GET', '/portfolios')).json()

/** The API answers 409 if the user already has a portfolio with this name. */
export const createPortfolio = async (name: string): Promise<PortfolioSummary> =>
  (await request('POST', '/portfolios', { name })).json()

export const getPortfolio = async (id: string): Promise<PortfolioDetails> =>
  (await request('GET', `/portfolios/${id}`)).json()

/** The API answers 409 if the user has no Anthropic or OpenAI key. */
export const uploadStatement = (portfolioId: string, file: File) =>
  upload(`/portfolios/${portfolioId}/reports/upload-link`, file)

/** Adds files that were uploaded together. The API reads them later, and returns the ones it refused, with the reason. */
export const addUpload = async (
  portfolioId: string,
  files: { file_id: string; file_name: string }[],
): Promise<{ file_name: string; reason: string }[]> =>
  (await (await request('POST', `/portfolios/${portfolioId}/uploads`, { files })).json()).refused
