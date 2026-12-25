import { useCallback, useEffect, useRef, useState } from 'react'
import { requestHealth, type HealthResult } from './api/health'

const deadlineMs = 5_000

const messages = {
  loading: { title: 'Проверяем сервер и базу данных…' },
  ready: { title: 'Сервер и база данных готовы' },
  'database-unavailable': {
    title: 'База данных временно недоступна',
    guidance: 'Сервер отвечает. Повторите проверку, когда база данных снова будет доступна.',
  },
  'connection-error': {
    title: 'Не удалось подключиться к серверу',
    guidance: 'Проверьте соединение и повторите запрос.',
  },
  'unexpected-response': {
    title: 'Не удалось проверить состояние сервера',
    guidance: 'Сервер вернул неожиданный ответ. Повторите проверку.',
  },
}

export default function App() {
  const [status, setStatus] = useState<HealthResult | 'loading'>('loading')
  const active = useRef<{ controller: AbortController; timeout: number } | null>(null)

  const check = useCallback(() => {
    if (active.current) return

    const controller = new AbortController()
    const deadline = performance.now() + deadlineMs

    function finish(result: HealthResult, timedOut = false) {
      if (active.current?.controller !== controller) return
      window.clearTimeout(active.current.timeout)
      active.current = null

      // Decoding can finish after the deadline before the timer callback runs.
      const expired = timedOut || performance.now() >= deadline
      if (expired) controller.abort()
      setStatus(expired ? 'connection-error' : result)
    }

    const timeout = window.setTimeout(() => finish('connection-error', true), deadlineMs)

    active.current = { controller, timeout }
    setStatus('loading')
    void requestHealth(controller.signal).then(finish)
  }, [])

  useEffect(() => {
    function cancelActive() {
      const current = active.current
      if (!current) return false
      active.current = null
      window.clearTimeout(current.timeout)
      current.controller.abort()
      return true
    }

    function onPageHide() {
      if (cancelActive()) setStatus('connection-error')
    }

    window.addEventListener('pagehide', onPageHide)
    check()

    return () => {
      window.removeEventListener('pagehide', onPageHide)
      cancelActive()
    }
  }, [check])

  const message = messages[status]

  return (
    <main className="screen">
      <h1>Семейный помощник</h1>
      <section className="panel" aria-labelledby="health-heading">
        <h2 id="health-heading">Проверка подключения</h2>

        <div className="result" data-status={status} role="status" aria-atomic="true">
          <p className="status-title">{message.title}</p>
          {'guidance' in message && <p className="guidance">{message.guidance}</p>}
        </div>

        <button type="button" disabled={status === 'loading'} onClick={check}>
          Проверить снова
        </button>
      </section>
    </main>
  )
}
