import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import * as client from '../api/client'
import LocationChat from '../operator/LocationChat'
import { insertMention, mentionQuery } from '../operator/mentions'

const MESSAGE = {
  id: 'm1', workstation_id: 'ws1', body: 'Hi @bob.smith, line stopped', author_name: 'ann',
  author_role: 'operator', created_at: '2026-06-02T08:00:00Z', job_id: null, job_number: null,
  image_url: null, mentions: [{ id: 2, username: 'bob.smith', display_name: 'Bob Smith' }],
}

function mount(props = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <LocationChat workstationId="ws1" events={[]} initialTab="chat" {...props} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.restoreAllMocks())

describe('mention helpers', () => {
  it('finds the @query at the caret and inserts the username', () => {
    expect(mentionQuery('hello @bo')).toBe('bo')
    expect(mentionQuery('mail a@b')).toBe(null)
    expect(mentionQuery('hello')).toBe(null)
    expect(insertMention('hello @bo', 9, 'bob.smith')).toEqual({ text: 'hello @bob.smith ', caret: 17 })
  })
})

describe('LocationChat mentions', () => {
  it('highlights structured mentions and focuses the linked message', async () => {
    vi.spyOn(client.api, 'workstationChat').mockResolvedValue({ messages: [MESSAGE] })
    mount({ focusMessageId: 'm1' })
    expect(await screen.findByTestId('chat-mention')).toHaveTextContent('@bob.smith')
    expect(screen.getByTestId('chat-focused-message')).toHaveTextContent('line stopped')
  })

  it('suggests people after @ and inserts the chosen one', async () => {
    vi.spyOn(client.api, 'workstationChat').mockResolvedValue({ messages: [] })
    const suggest = vi.spyOn(client.api, 'chatMentionable').mockResolvedValue({
      results: [{ id: 2, username: 'bob.smith', display_name: 'Bob Smith' }],
    })
    const post = vi.spyOn(client.api, 'postWorkstationChat').mockResolvedValue({ ...MESSAGE, id: 'm2' })
    mount()
    const input = screen.getByLabelText('Location chat message')
    await userEvent.type(input, 'Please check @bo')
    await vi.waitFor(() => expect(suggest).toHaveBeenLastCalledWith('ws1', 'bo', expect.anything()))
    await userEvent.click(await screen.findByRole('button', { name: /@bob\.smith/ }))
    expect(input).toHaveValue('Please check @bob.smith ')
    expect(screen.queryByTestId('mention-suggestions')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(post).toHaveBeenCalledWith('ws1', expect.objectContaining({ body: 'Please check @bob.smith ' }))
  })
})
