import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { apiFetch } from '../auth/client'
import AIConnections from './AIConnections'

vi.mock('../auth/client', () => ({ apiFetch: vi.fn() }))
const fetcher = vi.mocked(apiFetch)
afterEach(() => fetcher.mockReset())

it('keeps external choices off until allowed, local authorization does not send keys', async () => {
  const user = userEvent.setup()
  fetcher.mockResolvedValueOnce(Response.json({ mode: 'personal', external_allowed: false }))
    .mockResolvedValueOnce(Response.json({ mode: 'personal', enabled: true, providers: ['ollama'] }))
  render(<AIConnections />)
  expect(fetcher).not.toHaveBeenCalled()
  await user.click(screen.getByText('AI 设置'))
  expect(await screen.findByText(/我的个人环境/)).toBeVisible()
  expect(screen.getByRole('checkbox')).toBeDisabled()
  await user.click(screen.getByText('仅用本机 Ollama'))
  expect(await screen.findByText(/已授权 · ollama/)).toBeVisible()
  expect(JSON.parse(String(fetcher.mock.calls[1][1]?.body))).toEqual({action:'connect', provider:'ollama', consent:false, free_only:false})
})

it('only connects own account after consent and clears the key on submit and disconnect', async () => {
  const user = userEvent.setup()
  const base = { mode: 'user_connected', external_allowed: true }
  fetcher.mockResolvedValueOnce(Response.json(base))
    .mockResolvedValueOnce(Response.json({ ...base, enabled: true, external_requests: true, providers: ['gemini'] }))
    .mockResolvedValueOnce(Response.json(base))
  render(<AIConnections cloud />)
  await user.click(screen.getByText('AI 设置'))
  expect(await screen.findByRole('button', { name: 'Connect with OpenRouter' })).toBeDisabled()
  expect(screen.queryByText('仅用本机 Ollama')).toBeNull()
  await user.click(screen.getByRole('checkbox'))
  const key = screen.getByLabelText('自定义 Key')
  await user.type(key, 'synthetic-only-key')
  await user.click(screen.getByText('连接我的 Key'))
  expect(key).toHaveValue('')
  expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage)).not.toContain('synthetic-only-key')
  await user.click(screen.getByText('断开并清除本地凭证'))
  await waitFor(() => expect(screen.getByText(/未连接/)).toBeVisible())
  expect(String(fetcher.mock.calls[2][1]?.body)).not.toContain('synthetic-only-key')
})
