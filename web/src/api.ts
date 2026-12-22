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

// When running locally, Vite passes /api on to services/api/local.py
const API_URL = import.meta.env.VITE_API_URL ?? '/api'

// The backend is off when nobody has used it for 15 minutes, and answers 503 while it starts
const RETRY_MS = 3_000
const GIVE_UP_MS = 180_000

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
    if (response.status !== 503 || Date.now() > giveUpAt) throw new Error(`${method} ${path}: ${response.status}`)
    await new Promise((resolve) => setTimeout(resolve, RETRY_MS))
  }
}

export const listPlugins = async (): Promise<Plugin[]> => (await request('GET', '/plugins')).json()

export const saveKey = async (pluginId: string, key: string) => {
  await request('PUT', `/plugins/${pluginId}/key`, { api_key: key })
}

export const removeKey = async (pluginId: string) => {
  await request('DELETE', `/plugins/${pluginId}/key`)
}
