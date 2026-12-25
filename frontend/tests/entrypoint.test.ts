// @vitest-environment jsdom
// @vitest-environment-options {"url": "https://localhost:9443/"}
/// <reference types="vite/client" />

import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

const modules = import.meta.glob('../src/**/*.{js,jsx,ts,tsx}')

function page() {
  const entry = resolve(import.meta.dirname, '../index.html')
  expect(existsSync(entry), 'The browser needs frontend/index.html').toBe(true)
  return new DOMParser().parseFromString(readFileSync(entry, 'utf8'), 'text/html')
}

afterEach(() => {
  vi.unstubAllGlobals()
})

it('AC-09: supplies a device-width viewport and permits zoom', () => {
  const viewport = page().querySelector('meta[name=viewport]')?.getAttribute('content')
  expect(viewport).toMatch(/width\s*=\s*device-width/i)
  expect(viewport).toMatch(/initial-scale\s*=\s*1(?:\.0+)?(?:\s*,|$)/i)
  expect(viewport).not.toMatch(/user-scalable\s*=\s*(no|0)|maximum-scale\s*=\s*1(?:\.0+)?(?:\s*,|$)/i)
})

it('AC-03/04: boots the actual page with a single request, including in development', async () => {
  const html = page()
  const script = html.querySelector('script[type="module"][src]')
  const path = new URL(script?.getAttribute('src') ?? '', location.href)
  const boot = modules['..' + path.pathname]
  expect(boot, 'The HTML entry must load the application module').toBeDefined()

  document.body.innerHTML = html.body.innerHTML
  const fetchMock = vi.fn(async () => Response.json({ status: 'ok' }, {
    headers: { 'Cache-Control': 'no-store' },
  }))
  vi.stubGlobal('fetch', fetchMock)
  await act(async () => { await boot() })

  await screen.findByText('Сервер и база данных готовы')
  expect(fetchMock).toHaveBeenCalledTimes(1)
})
