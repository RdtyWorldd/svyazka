import { MessageOutlined, SendOutlined } from '@ant-design/icons'
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, Input } from 'antd'
import { Fragment, useLayoutEffect, useRef, useState, type ReactNode } from 'react'

import { api, ApiError, refreshInterval, type Message } from './api'
import { dayLabel, messageTime, timestamp } from './format'
import { Loading, Placeholder, RequestError } from './ui'

const pageSize = 50

interface ConversationProps {
  token: string
  userId: number
  kind: 'chats' | 'discussions'
  id: number
  title: string
  subtitle?: string
  icon: ReactNode
  readOnly?: string
  onBack: () => void
}

export function Conversation({ token, userId, kind, id, title, subtitle, icon, readOnly, onBack }: ConversationProps) {
  const [draft, setDraft] = useState('')
  const log = useRef<HTMLDivElement>(null)
  const followLatest = useRef(true)
  const readingPosition = useRef<{ height: number; top: number; pages: number } | null>(null)
  const cache = useQueryClient()
  const queryKey = ['history', kind, id]
  const path = `/${kind}/${id}/messages`
  const history = useInfiniteQuery({
    queryKey,
    initialPageParam: null as number | null,
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({ limit: String(pageSize) })
      if (pageParam !== null) params.set('before_id', String(pageParam))
      return api<Message[]>(`${path}?${params}`, { token, signal })
    },
    getNextPageParam: (page) => page.length === pageSize ? page[0].id : undefined,
    refetchInterval: refreshInterval,
  })

  const send = useMutation({
    mutationFn: (text: string) => {
      const body = new FormData()
      body.set('text', text)
      return api<Message>(path, { token, method: 'POST', body })
    },
    onSuccess: () => {
      followLatest.current = true
      setDraft('')
      void cache.invalidateQueries({ queryKey })
      if (kind === 'chats') void cache.invalidateQueries({ queryKey: ['chats'] })
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 403 && kind === 'chats') {
        void cache.invalidateQueries({ queryKey: ['chats'] })
      }
    },
  })

  useLayoutEffect(() => {
    const box = log.current
    if (!box || !history.data) return

    const anchor = readingPosition.current
    if (anchor && history.data.pages.length > anchor.pages) {
      box.scrollTop = anchor.top + box.scrollHeight - anchor.height
      readingPosition.current = null
    } else if (followLatest.current) {
      box.scrollTop = box.scrollHeight
    }
  }, [history.data])

  async function loadOlder() {
    const box = log.current
    if (!box || !history.data || !history.hasNextPage || history.isFetching) return

    const anchor = { height: box.scrollHeight, top: box.scrollTop, pages: history.data.pages.length }
    readingPosition.current = anchor
    followLatest.current = false
    const next = await history.fetchNextPage()
    if (next.isFetchNextPageError && readingPosition.current === anchor) readingPosition.current = null
  }

  function submit() {
    if (!readOnly && draft.trim() && !send.isPending) send.mutate(draft.trim())
  }

  const messages = history.data?.pages.slice().reverse().flat() ?? []
  const denied = history.error instanceof ApiError && [401, 403, 404].includes(history.error.status)
  const canWrite = history.data && !denied && !readOnly

  return (
    <>
      <header className="conversation-header">
        <Button type="text" className="conversation-back" onClick={onBack}>Назад</Button>
        {icon}
        <div className="conversation-heading">
          <h2>{title}</h2>
          {subtitle && <div>{subtitle}</div>}
        </div>
      </header>

      <div
        className="message-log"
        aria-label="История переписки"
        ref={log}
        onScroll={(event) => {
          const box = event.currentTarget
          followLatest.current = box.scrollHeight - box.clientHeight - box.scrollTop < 80
        }}
      >
        {history.isPending && <Loading />}
        {history.isError && !history.isFetchNextPageError && <RequestError error={history.error} retry={() => void history.refetch()} />}
        {!denied && history.data && (
          <div className="message-timeline">
            {history.hasNextPage && (
              <div className="history-more">
                <Button loading={history.isFetchingNextPage} disabled={history.isRefetching} onClick={() => void loadOlder()}>Более ранние сообщения</Button>
                {history.isFetchNextPageError && <RequestError error={history.error} />}
              </div>
            )}
            {!messages.length && <Placeholder icon={<MessageOutlined />}>Сообщений пока нет</Placeholder>}
            {messages.map((message, index) => {
              const date = timestamp(message.created_at)
              const previous = messages[index - 1]
              const firstOfDay = !previous || date.toDateString() !== timestamp(previous.created_at).toDateString()
              const own = userId === message.sender_id
              return (
                <Fragment key={message.id}>
                  {firstOfDay && <div className="message-day"><span>{dayLabel(date)}</span></div>}
                  <article className={`message-row${own ? ' message-row--own' : ''}`}>
                    <div className="message-bubble">
                      {message.sender_name && <div className="message-author">{message.sender_name}</div>}
                      <div className="message-text">{message.text || (message.attachments.length ? 'Вложение' : '')}</div>
                      <time className="message-time" dateTime={date.toISOString()}>{messageTime(date)}</time>
                    </div>
                  </article>
                </Fragment>
              )
            })}
          </div>
        )}
      </div>

      {readOnly && !denied && <div className="conversation-disabled">{readOnly}</div>}
      {canWrite && (
        <form className="composer" onSubmit={(event) => { event.preventDefault(); submit() }}>
          {send.isError && <RequestError error={send.error} />}
          <div className="composer-controls">
            <Input.TextArea
              rows={1}
              autoSize={{ minRows: 1, maxRows: 5 }}
              placeholder="Напишите сообщение"
              aria-label="Сообщение"
              value={draft}
              readOnly={send.isPending}
              onChange={(event) => setDraft(event.target.value)}
              onPressEnter={(event) => {
                if (!event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  submit()
                }
              }}
            />
            <Button
              type="primary"
              htmlType="submit"
              icon={<SendOutlined />}
              aria-label="Отправить"
              loading={send.isPending}
              disabled={!draft.trim()}
            />
          </div>
        </form>
      )}
    </>
  )
}
