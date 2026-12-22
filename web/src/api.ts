import { fetchAuthSession } from 'aws-amplify/auth'

export interface Plugin {
  id: string
  name: string
  description: string
  logo_file: string
  background_color: string
  key_url: string
  /** null when the user hasn't connected it */
  key_last4: string | null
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

async function request(method: string, path: string, body?: object): Promise<Response> {
  const giveUpAt = Date.now() + GIVE_UP_MS
  while (true) {
    const { tokens } = await fetchAuthSession()
    const response = await fetch(API_URL + path, {
      method,
      headers: { authorization: `Bearer ${tokens?.accessToken}`, 'content-type': 'application/json' },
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

export const listIdeas = async (): Promise<Idea[]> => (await request('GET', '/watchlist')).json()

/** The API checks and names the idea first. It answers 400 with the reason if it refuses it. */
export const addIdea = async (idea: NewIdea): Promise<Idea> => (await request('POST', '/watchlist', idea)).json()

export const removeIdea = async (id: string) => {
  await request('DELETE', `/watchlist/${id}`)
}
