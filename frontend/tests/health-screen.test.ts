// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://localhost:9443/"}
/// <reference types="vite/client" />

import { createElement, type ComponentType } from 'react'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const loading = 'Проверяем сервер и базу данных…'
const ready = 'Сервер и база данных готовы'
const unavailable = 'База данных временно недоступна'
const disconnected = 'Не удалось подключиться к серверу'
const unexpected = 'Не удалось проверить состояние сервера'

const pages = import.meta.glob<{ default: ComponentType }>('../src/App.tsx', { eager: true })
const fetchMock = vi.fn<typeof fetch>()

function openScreen() {
  const page = pages['../src/App.tsx']
  expect(page, 'The Mini App needs its React screen at src/App.tsx').toBeDefined()
  return render(createElement(page.default))
}

function retryButton() {
  return screen.getByRole<HTMLButtonElement>('button', { name: 'Проверить снова' })
}

function requestAt(index: number) {
  const [input, init] = fetchMock.mock.calls[index]
  const target = input instanceof Request ? input : new URL(input, location.href)
  return new Request(target, init)
}

function healthy() {
  return Response.json({ status: 'ok' }, { headers: { 'Cache-Control': 'no-store' } })
}

function databaseDown() {
  return Response.json(
    { status: 'unavailable' },
    { status: 503, headers: { 'Cache-Control': 'no-store' } },
  )
}

async function expectStatus(message: string) {
  const text = await screen.findByText(message)
  expect(text.closest('[role="status"], [role="alert"], [aria-live="polite"], [aria-live="assertive"]')).not.toBeNull()
  expect(retryButton().disabled).toBe(false)
  expect(screen.queryByText(loading)).toBeNull()
}

function guidanceText() {
  const page = document.body.cloneNode(true) as HTMLElement
  page.querySelectorAll('button').forEach(button => button.remove())
  return page.textContent ?? ''
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('AC-03/04/09: requests health once, blocks concurrent retries and supports the keyboard', async () => {
  const user = userEvent.setup()
  const pending = Promise.withResolvers<Response>()
  fetchMock.mockReturnValueOnce(pending.promise).mockResolvedValueOnce(healthy())
  openScreen()

  screen.getByRole('heading', { name: 'Семейный помощник' })
  screen.getByText('Проверка подключения')
  screen.getByText(loading)
  expect(retryButton().disabled).toBe(true)
  await user.click(retryButton())
  expect(fetchMock).toHaveBeenCalledTimes(1)

  const request = requestAt(0)
  expect(request.url).toBe('https://localhost:9443/health')
  expect(request.method).toBe('GET')
  expect(request.cache).toBe('no-store')
  expect(request.headers.has('authorization')).toBe(false)
  expect(request.body).toBeNull()

  pending.resolve(healthy())
  await expectStatus(ready)
  await user.tab()
  expect(document.activeElement).toBe(retryButton())
  await user.keyboard('{Enter}')
  await expectStatus(ready)
  expect(fetchMock).toHaveBeenCalledTimes(2)
})

it('AC-03/05/06: checks 200 → 503 → 200 on the same screen', async () => {
  const second = Promise.withResolvers<Response>()
  fetchMock.mockResolvedValueOnce(healthy()).mockReturnValueOnce(second.promise)
    .mockResolvedValueOnce(healthy())
  openScreen()
  await expectStatus(ready)

  fireEvent.click(retryButton())
  expect(retryButton().disabled).toBe(true)
  screen.getByText(loading)
  expect(screen.queryByText(ready)).toBeNull()
  fireEvent.click(retryButton())
  expect(fetchMock).toHaveBeenCalledTimes(2)
  second.resolve(databaseDown())
  await expectStatus(unavailable)
  const advice = guidanceText()
  expect(advice).toMatch(/сервер/i)
  expect(advice).toMatch(/ответ|отвеча|отклик|работа|доступен|на связи/i)
  expect(advice).toMatch(/повтор|попробу|проверь|проверить|ещ[её] раз/i)
  expect(advice).toMatch(/когда|после|как только|восстанов|заработа|возобнов|запуст/i)
  expect(screen.queryByText(ready)).toBeNull()

  fireEvent.click(retryButton())
  await expectStatus(ready)
  expect(screen.queryByText(unavailable)).toBeNull()
  expect(fetchMock).toHaveBeenCalledTimes(3)
  for (const index of [0, 1, 2]) {
    expect(requestAt(index).url).toBe('https://localhost:9443/health')
    expect(requestAt(index).method).toBe('GET')
  }
})

it.each([
  { status: ready, reply: async () => healthy() },
  { status: unavailable, reply: async () => databaseDown() },
  { status: disconnected, reply: async () => { throw new TypeError('offline') } },
])('AC-03/05/07: waits for user action after "$status"', async ({ status, reply }) => {
  vi.useFakeTimers()
  fetchMock.mockImplementationOnce(reply)
  await act(async () => { openScreen() })
  screen.getByText(status)
  expect(retryButton().disabled).toBe(false)
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
  expect(fetchMock).toHaveBeenCalledTimes(1)
  screen.getByText(status)
  expect(retryButton().disabled).toBe(false)
})

it.each(['offline', '502', '504'])('AC-07: recovers after %s and hides raw errors', async failure => {
  fetchMock.mockResolvedValueOnce(healthy())
  if (failure === 'offline') {
    fetchMock.mockRejectedValueOnce(new TypeError('fake-network-detail'))
  } else {
    fetchMock.mockResolvedValueOnce(new Response('fake-network-detail', { status: Number(failure) }))
  }
  fetchMock.mockResolvedValueOnce(healthy())
  openScreen()
  await expectStatus(ready)
  fireEvent.click(retryButton())
  await expectStatus(disconnected)
  expect(screen.queryByText(ready)).toBeNull()
  expect(screen.queryByText(unavailable)).toBeNull()
  const advice = guidanceText()
  expect(advice).toMatch(/проверь|проверить|убедит|восстановит/i)
  expect(advice).toMatch(/соединен|интернет|сеть|сети|подключение/i)
  expect(advice).toMatch(/повтор|попробу|снова|ещ[её] раз/i)
  expect(document.body.textContent).not.toContain('fake-network-detail')
  fireEvent.click(retryButton())
  await expectStatus(ready)
  expect(screen.queryByText(disconnected)).toBeNull()
})

it.each([
  [404, 'application/json', '{"status":"ok"}'],
  [405, 'application/json', '{"status":"ok"}'],
  [500, 'application/json', '{"status":"unavailable"}'],
  [200, 'text/html', '<html>fake-internal-detail</html>'],
  [200, 'text/html', '{"status":"ok"}'],
  [503, 'text/html', '{"status":"unavailable"}'],
  [200, 'application/json', '{"status":'],
  [200, 'application/json', 'null'],
  [200, 'application/json', '{}'],
  [200, 'application/json', '{"status":"unknown"}'],
  [200, 'application/json', '{"status":"unavailable"}'],
  [503, 'application/json', '{"status":"ok"}'],
  [200, 'application/json', '{"status":"ok","detail":"fake-internal-detail"}'],
  [503, 'application/json', '{"status":"unavailable","detail":"fake-internal-detail"}'],
] as const)('AC-08: rejects %i %s %s', async (status, type, body) => {
  fetchMock.mockResolvedValueOnce(new Response(body, {
    status,
    headers: { 'Content-Type': type, 'Cache-Control': 'no-store' },
  })).mockResolvedValueOnce(healthy())
  openScreen()
  await expectStatus(unexpected)
  expect(screen.queryByText(ready)).toBeNull()
  expect(screen.queryByText(unavailable)).toBeNull()
  expect(document.body.textContent).not.toContain('fake-internal-detail')
  fireEvent.click(retryButton())
  await expectStatus(ready)
})

it.each(['headers', 'body'])('AC-07: aborts while waiting for %s at the 5s deadline', async phase => {
  vi.useFakeTimers()
  const response = Promise.withResolvers<Response>()
  fetchMock.mockReturnValueOnce(response.promise).mockResolvedValueOnce(healthy())
  openScreen()
  const { signal } = requestAt(0)
  if (phase === 'headers') {
    signal.addEventListener('abort', () => response.reject(signal.reason), { once: true })
  } else {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000)
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          signal.addEventListener('abort', () => controller.error(signal.reason), { once: true })
        },
      })
      response.resolve(new Response(stream, {
        status: 503,
        headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
      }))
    })
  }
  await act(async () => { await vi.advanceTimersByTimeAsync(phase === 'body' ? 2_999 : 4_999) })
  expect(signal.aborted).toBe(false)
  screen.getByText(loading)
  await act(async () => { await vi.advanceTimersByTimeAsync(1) })
  expect(signal.aborted).toBe(true)
  screen.getByText(disconnected)
  expect(retryButton().disabled).toBe(false)
  await act(async () => { fireEvent.click(retryButton()) })
  screen.getByText(ready)
  expect(fetchMock).toHaveBeenCalledTimes(2)
})

it('AC-07: a late 503 decoder cannot replace a fresh 200 on the same screen', async () => {
  vi.useFakeTimers()
  // The transport has already delivered the response. A pending decoder can
  // finish even after the caller has cancelled the original request.
  const decoding = Promise.withResolvers<{ status: string }>()
  const first = databaseDown()
  vi.spyOn(first, 'json').mockReturnValue(decoding.promise)
  vi.spyOn(first, 'text').mockImplementation(async () => JSON.stringify(await decoding.promise))
  fetchMock.mockResolvedValueOnce(first).mockResolvedValueOnce(healthy())
  await act(async () => { openScreen() })
  const { signal } = requestAt(0)
  expect(signal.aborted).toBe(false)
  screen.getByText(loading)

  await act(async () => { await vi.advanceTimersByTimeAsync(5_000) })
  expect(signal.aborted).toBe(true)
  screen.getByText(disconnected)
  expect(retryButton().disabled).toBe(false)
  await act(async () => { fireEvent.click(retryButton()) })
  screen.getByText(ready)

  await act(async () => { decoding.resolve({ status: 'unavailable' }) })
  expect(fetchMock).toHaveBeenCalledTimes(2)
  screen.getByText(ready)
  expect(screen.queryByText(unavailable)).toBeNull()
  expect(retryButton().disabled).toBe(false)
})

it('AC-07: aborts an unfinished request when closing the screen', () => {
  fetchMock.mockReturnValueOnce(new Promise<Response>(() => {}))
  const { unmount } = openScreen()
  const { signal } = requestAt(0)
  expect(signal.aborted).toBe(false)
  unmount()
  expect(signal.aborted).toBe(true)
})

it.each([
  [502, 'application/json', disconnected],
  [504, 'application/json', disconnected],
  [404, 'application/json', unexpected],
  [200, 'text/html', unexpected],
  [503, 'text/html', unexpected],
] as const)('AC-03/07: stops the open %i %s response before retry', async (status, type, message) => {
  const cancel = vi.fn()
  const body = new ReadableStream<Uint8Array>({ cancel })
  fetchMock.mockResolvedValueOnce(new Response(body, {
    status,
    headers: { 'Content-Type': type, 'Cache-Control': 'no-store' },
  })).mockResolvedValueOnce(healthy())
  openScreen()
  await expectStatus(message)

  const stopped = cancel.mock.calls.length > 0 || requestAt(0).signal.aborted
  expect(stopped, 'Retry is available while the previous body is still open').toBe(true)
  fireEvent.click(retryButton())
  await expectStatus(ready)
  expect(fetchMock).toHaveBeenCalledTimes(2)
})

it('AC-07: rejects a 200 that finishes after the deadline before the timer runs', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const clock = vi.spyOn(performance, 'now').mockReturnValue(0)
  try {
    const headers = Promise.withResolvers<Response>()
    const content = Promise.withResolvers<string>()
    const stream = new ReadableStream<Uint8Array>({
      async start(controller) {
        controller.enqueue(new TextEncoder().encode(await content.promise))
        controller.close()
      },
    })
    fetchMock.mockReturnValueOnce(headers.promise)
    openScreen()
    clock.mockReturnValue(4_800)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4_800)
      headers.resolve(new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
      }))
    })
    screen.getByText(loading)

    // The response continuation runs before the event loop can dispatch the overdue timer.
    clock.mockReturnValue(5_100)
    await act(async () => { content.resolve('{"status":"ok"}') })
    expect(screen.queryByText(ready)).toBeNull()
    screen.getByText(disconnected)
    expect(retryButton().disabled).toBe(false)
  } finally {
    clock.mockRestore()
  }
})

it('AC-03/07: cancels a pending check when entering BFCache and permits a manual retry', async () => {
  const pending = Promise.withResolvers<Response>()
  fetchMock.mockReturnValueOnce(pending.promise).mockResolvedValueOnce(databaseDown())
  openScreen()
  const { signal } = requestAt(0)
  expect(signal.aborted).toBe(false)
  act(() => { window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })) })
  expect.soft(signal.aborted).toBe(true)

  act(() => { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })) })
  expect.soft(retryButton().disabled).toBe(false)
  await act(async () => { pending.resolve(healthy()) })
  expect.soft(screen.queryByText(ready)).toBeNull()
  expect(fetchMock).toHaveBeenCalledTimes(1)
  fireEvent.click(retryButton())
  await expectStatus(unavailable)
  expect(fetchMock).toHaveBeenCalledTimes(2)
})
