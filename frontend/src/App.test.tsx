import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '@/App'

describe('App health check view', () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('displays backend health details when connected', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          status: 'ok',
          service: 'WireQuote API',
          version: '0.1.0',
          environment: 'development',
          timestamp: '2026-12-08T13:00:00Z',
        }),
      }),
    )

    render(<App />)

    await waitFor(() => {
      expect(screen.getByTestId('connection-status')).toHaveTextContent(
        'Backend Connected',
      )
    })

    expect(screen.getByText('WireQuote API')).toBeInTheDocument()
    expect(screen.getByText('0.1.0')).toBeInTheDocument()
  })

  it('displays error message when backend is unreachable and allows retry', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new Error('Network error'))
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          status: 'ok',
          service: 'WireQuote API',
          version: '0.1.0',
          environment: 'development',
          timestamp: '2026-12-08T13:05:00Z',
        }),
      })

    vi.stubGlobal('fetch', fetchMock)

    render(<App />)

    await waitFor(() => {
      expect(screen.getByTestId('connection-status')).toHaveTextContent(
        'Backend Unreachable',
      )
    })
    expect(screen.getByRole('alert')).toHaveTextContent('Network error')

    fireEvent.click(screen.getByRole('button', { name: 'Re-check Health' }))

    await waitFor(() => {
      expect(screen.getByTestId('connection-status')).toHaveTextContent(
        'Backend Connected',
      )
    })
  })
})

