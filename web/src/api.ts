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
}

export interface Idea extends NewIdea {
  id: string
  name: string
}

export interface Paper {
  id: string
  file_name: string
  /** The name in the paper itself. null for papers from before this was kept. */
  research_paper_name: string | null
  created_at: string
  /** How many of its checks, against portfolios and watchlist ideas, are in each state */
  checks: { pending: number; done: number; failed: number }
  /** The portfolios it would interest, best fit first */
  portfolios: { portfolio_name: string; score: number }[]
  /** The ideas it matches by at least 50%, best match first */
  matches: { idea_name: string; match_pct: number }[]
}

/** What to call a paper on the page */
export const nameOf = (paper: Paper) => paper.research_paper_name ?? paper.file_name

/** Where a paper came from. The links work for an hour, except the email's. */
export interface PaperSource {
  type: 'EMAIL' | 'UPLOAD'
  /** Opens the email, or downloads the PDF */
  url: string
  /** Shows the PDF */
  pdf_url: string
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

export interface NoteSummary {
  id: string
  name: string
  updated_at: string
}

/** What Jimmy says about a thought in the note */
export interface NoteComment {
  id: string
  /** Its whole text, since paragraphs have no lasting ID in a Word file */
  paragraph: string
  /** The words in it that the comment is about, or all of it */
  quote: string
  comment: string
  /** What accepting it changes, in order. old_text is some words in the paragraph, or all of it, and an empty new_text removes them. */
  edits: { paragraph: string; old_text: string; new_text: string }[]
  /** What accepting it adds after the paragraph */
  passage: string | null
  /** Jimmy hasn't responded yet. The comment is empty until then. */
  answering: boolean
  /** Why Jimmy didn't respond */
  problem: string | null
}

export interface NoteDetails extends NoteSummary {
  /** Fetches the Word file, for 10 minutes. null if it hasn't been saved yet. */
  url: string | null
  /** Whether the user has a key the agent can use */
  agent_available: boolean
  /** It's judging something now */
  agent_reading: boolean
  comments: NoteComment[]
}

export interface ChatSummary {
  id: string
  /** Its first question, shortened */
  name: string
}

/** Where something in an answer came from */
export interface ChatSource {
  /** null if it isn't one of the user's items, such as a news article */
  type: 'RESEARCH_PAPER' | 'NOTE' | 'WATCHLIST' | 'PORTFOLIO' | 'CHAT' | 'USER_PROFILE' | null
  item_id: string | null
  name: string
  /** Such as page 6 */
  place: string | null
  url: string | null
}

/** What Jimmy has done and written so far, sent over the socket while he's still at it. A finished answer comes without it. */
export interface LiveAnswer {
  steps: string[]
  /** null until he starts to answer */
  seconds: number | null
  answer: string
  /** For a question in a note */
  passage: string | null
}

export interface ChatQuestion {
  id: string
  question: string
  /** What Jimmy did before he answered, a short line for each */
  steps: string[]
  /** How long that took. null for answers from before this was kept. */
  seconds: number | null
  status: 'PENDING' | 'DONE' | 'FAILED'
  /** In Markdown. null until it's done. */
  answer: string | null
  sources: ChatSource[]
  /** Why it failed */
  problem: string | null
}

/** Something Jimmy has learned about the user */
export interface Finding {
  id: string
  finding: string
  /** Most first. `what` is one of them, such as note, or opened paper. */
  seen_in: { what: string; count: number }[]
}

export interface ChatDetails {
  id: string
  /** Oldest first */
  questions: ChatQuestion[]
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

export type Opened = 'PAPER_OPENED' | 'PAPER_SOURCE_OPENED' | 'PROFILE_OPENED' | 'NOTE_OPENED'

/** Tells the API that the user opened something. Nothing on the page depends on it. */
export const saveOpened = (action: Opened, itemId: string) => {
  request('POST', '/events', { action, item_id: itemId }).catch(() => {})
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
  await sendToS3(url, fields, file)
  return upload_id
}

const sendToS3 = async (url: string, fields: Record<string, string>, file: Blob) => {
  const form = new FormData()
  for (const [name, value] of Object.entries(fields)) form.append(name, value)
  // S3 ignores anything after the file
  form.append('file', file)
  const response = await fetch(url, { method: 'POST', body: form })
  if (!response.ok) throw new Error(`S3 answered ${response.status}`)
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

export const listNotes = async (): Promise<NoteSummary[]> => {
  await renaming
  return (await request('GET', '/notes')).json()
}

export const createNote = async (name: string): Promise<NoteSummary> =>
  (await request('POST', '/notes', { name })).json()

export const getNote = async (id: string): Promise<NoteDetails> => (await request('GET', `/notes/${id}`)).json()

// The list waits for it, so that it has the new name when the user has just left the note
let renaming: Promise<unknown> = Promise.resolve()

export const renameNote = (id: string, name: string) => {
  const saved = renaming.then(() => request('PUT', `/notes/${id}`, { name }))
  renaming = saved.catch(() => {})
  return saved
}

/** Replaces the note's Word file. It goes straight to S3, since it can be too big for the API. */
export const saveNote = async (id: string, file: Blob) => {
  const { url, fields } = await (await request('POST', `/notes/${id}/save-link`)).json()
  await sendToS3(url, fields, file)
  await request('POST', `/notes/${id}/saved`)
}

/** Has the agent judge the paragraphs in these positions. The note's socket says when it's done. */
export const readNote = async (id: string, paragraphs: string[], fresh: number[]) => {
  await request('POST', `/notes/${id}/read`, { paragraphs, new: fresh })
}

export const answerNoteComment = async (id: string, commentId: string, status: 'ACCEPTED' | 'DISMISSED') => {
  await request('PUT', `/notes/${id}/comments/${commentId}`, { status })
}

/** Last used first. It also starts Jimmy's agent, so that it's ready for a question. */
export const listChats = async (): Promise<ChatSummary[]> => (await request('GET', '/chats')).json()

export const getChat = async (id: string): Promise<ChatDetails> => (await request('GET', `/chats/${id}`)).json()

/** Starts a new chat without a chat ID. The socket sends the answer as it's written, and says when it's done. The API answers 409 if the user has no Anthropic or OpenAI key. */
export const askJimmy = async (question: string, chatId?: string): Promise<{ chat_id: string; question_id: string }> =>
  (await request('POST', chatId ? `/chats/${chatId}/questions` : '/chats', { question })).json()

export const deleteChat = async (id: string) => {
  await request('DELETE', `/chats/${id}`)
}

/** Surest first */
export const listFindings = async (): Promise<Finding[]> => (await request('GET', '/user-profile/findings')).json()

export const removeFinding = async (id: string) => {
  await request('DELETE', `/user-profile/findings/${id}`)
}

/** Opens a WebSocket connection. Browsers can't send a login with one, so it's opened with a pass that works once. */
export const openSocket = async (): Promise<WebSocket> => {
  const { socket_pass } = await (await request('POST', '/notes/socket-pass')).json()
  const url = import.meta.env.VITE_SOCKET_URL ?? `ws://${location.host}/api/local-socket`
  const socket = new WebSocket(`${url}?pass=${socket_pass}`)
  await new Promise((resolve, reject) => {
    socket.onopen = resolve
    socket.onclose = reject
  })
  return socket
}
