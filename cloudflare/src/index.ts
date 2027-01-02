import { createApp } from './app'

export default createApp({
  fetch: (input, init) => fetch(input, init),
  now: () => Date.now(),
  uuid: () => crypto.randomUUID(),
  upstreamTimeoutMs: 25_000,
})
