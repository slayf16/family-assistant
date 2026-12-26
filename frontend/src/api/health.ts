import type { operations } from './generated'

type HealthResponses = operations['getHealth']['responses']

const expectedStatus = {
  200: 'ok',
  503: 'unavailable',
} satisfies {
  [Code in keyof HealthResponses]: HealthResponses[Code]['content']['application/json']['status']
}

export type HealthResult = 'ready' | 'database-unavailable' | 'connection-error' | 'unexpected-response'

export async function requestHealth(signal: AbortSignal): Promise<HealthResult> {
  let response: Response
  try {
    response = await fetch('/health', {
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'manual',
      signal,
    })
  } catch {
    return 'connection-error'
  }

  const { status, headers } = response
  const mediaType = headers.get('Content-Type')?.split(';', 1)[0].trim().toLowerCase()
  if ((status !== 200 && status !== 503) || mediaType !== 'application/json') {
    // Stop reading before enabling a retry, even if cancellation never settles.
    void response.body?.cancel().catch(() => {})
    return status === 502 || status === 504 ? 'connection-error' : 'unexpected-response'
  }

  let body: string
  try {
    body = await response.text()
  } catch {
    return 'connection-error'
  }

  let payload: unknown
  try {
    payload = JSON.parse(body)
  } catch {
    return 'unexpected-response'
  }

  if (typeof payload !== 'object' || payload === null || !('status' in payload)
      || payload.status !== expectedStatus[status] || Object.keys(payload).length !== 1) {
    return 'unexpected-response'
  }

  return status === 200 ? 'ready' : 'database-unavailable'
}
