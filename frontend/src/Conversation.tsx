import { Mute, useViewed } from './Notifications'
import { CloseOutlined, MessageOutlined, PaperClipOutlined, SendOutlined } from '@ant-design/icons'
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Input } from 'antd'
import { Fragment, useLayoutEffect, useRef, useState, type ClipboardEvent, type DragEvent, type ReactNode } from 'react'

import { api, ApiError, maxAttachmentSize, type Message } from './api'
import { ConversationAttachments, MessageAttachments } from './ConversationAttachments'
import { dayLabel, messageTime, timestamp } from './format'
import { Loading, Placeholder, RequestError } from './ui'

const pageSize = 50

interface DraftFile {
  id: number
  file: File
}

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
  const [draftFiles, setDraftFiles] = useState<DraftFile[]>([])
  const [fileError, setFileError] = useState<string | null>(null)
  const [attachmentsOpen, setAttachmentsOpen] = useState(false)
  const [draggingFiles, setDraggingFiles] = useState(false)
  const filePicker = useRef<HTMLInputElement>(null)
  const nextFileId = useRef(0)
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
  })

  const send = useMutation({
    mutationFn: ({ text, files }: { text: string; files: File[] }) => {
      const body = new FormData()
      body.set('text', text)
      for (const file of files) body.append('files', file)
      return api<Message>(path, { token, method: 'POST', body })
    },
    onSuccess: (_message, { files }) => {
      followLatest.current = true
      setDraft('')
      setDraftFiles([])
      setFileError(null)
      void cache.invalidateQueries({ queryKey })
      if (files.length) void cache.invalidateQueries({ queryKey: ['attachments', kind, id] })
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

  function addFiles(files: FileList | null) {
    const accepted: DraftFile[] = []
    const rejected: string[] = []
    for (const file of Array.from(files ?? [])) {
      if (file.size > maxAttachmentSize) rejected.push(file.name)
      else accepted.push({ id: nextFileId.current++, file })
    }
    setDraftFiles((current) => [...current, ...accepted])
    setFileError(rejected.length ? `Лимит на файл — 20 МиБ. Слишком большие файлы: ${rejected.join(', ')}.` : null)
  }

  const messages = history.data?.pages.slice().reverse().flat() ?? []
  const denied = history.error instanceof ApiError && [401, 403, 404].includes(history.error.status)
  const scope = (kind === 'chats' ? 'chat:' : 'discussion:') + id
  useViewed(denied ? undefined : scope, log, history.data)
  const canWrite = history.data && !denied && !readOnly
  const canAttach = canWrite && !send.isPending && !attachmentsOpen
  const hasDraft = Boolean(draft.trim() || draftFiles.length)

  function onDragOver(event: DragEvent<HTMLDivElement>) {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    event.dataTransfer.dropEffect = canAttach ? 'copy' : 'none'
    setDraggingFiles(Boolean(canAttach))
  }

  function onDragLeave(event: DragEvent<HTMLDivElement>) {
    if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) {
      setDraggingFiles(false)
    }
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    const { files, types } = event.dataTransfer
    if (!files.length && !types.includes('Files')) return
    event.preventDefault()
    setDraggingFiles(false)
    if (canAttach && files.length) addFiles(files)
  }

  function onPaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const { files } = event.clipboardData
    if (canAttach && files.length) {
      event.preventDefault()
      addFiles(files)
    }
  }

  function submit() {
    if (canWrite && hasDraft && !send.isPending) {
      send.mutate({ text: draft.trim(), files: draftFiles.map(({ file }) => file) })
    }
  }

  return (
    <div className="conversation-content" onDragOver={onDragOver} onDragLeave={onDragLeave} onDrop={onDrop}>
      <header className="conversation-header">
        <Button type="text" className="conversation-back" onClick={onBack}>Назад</Button>
        {icon}
        <div className="conversation-heading">
          <h2>
            <button type="button" className="conversation-title" title="Вложения" aria-haspopup="dialog" disabled={denied} onClick={() => setAttachmentsOpen(true)}>
              <span>{title}</span>
              <PaperClipOutlined aria-hidden="true" />
            </button>
          </h2>
          {subtitle && <div>{subtitle}</div>}
        </div>
        <Mute scope={scope} />
      </header>

      <div
        className="message-log"
        aria-label="История переписки"
        ref={log}
        data-room={scope}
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
                  <article data-message={message.id} className={`message-row${own ? ' message-row--own' : ''}`}>
                    <div className="message-bubble">
                      {message.sender_name && <div className="message-author">{message.sender_name}</div>}
                      {message.text && <div className="message-text">{message.text}</div>}
                      {!!message.attachments.length && <MessageAttachments attachments={message.attachments} token={token} />}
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
          {fileError && <Alert className="request-error" type="error" title={fileError} showIcon />}
          {!!draftFiles.length && (
            <ul className="composer-files">
              {draftFiles.map(({ id, file }) => (
                <li key={id}>
                  <span>{file.name}</span>
                  <Button
                    type="text"
                    size="small"
                    icon={<CloseOutlined aria-hidden="true" />}
                    aria-label={`Убрать ${file.name}`}
                    disabled={send.isPending}
                    onClick={() => setDraftFiles((current) => current.filter((entry) => entry.id !== id))}
                  />
                </li>
              ))}
            </ul>
          )}
          <div className="composer-controls">
            <input ref={filePicker} type="file" multiple hidden onChange={(event) => {
              addFiles(event.currentTarget.files)
              event.currentTarget.value = ''
            }} />
            <Button
              type="primary"
              icon={<PaperClipOutlined aria-hidden="true" style={{ fontSize: '1.375rem' }} />}
              aria-label="Прикрепить файлы"
              title="Прикрепить файлы"
              disabled={send.isPending}
              onClick={() => filePicker.current?.click()}
            />
            <Input.TextArea
              rows={1}
              autoSize={{ minRows: 1, maxRows: 5 }}
              placeholder="Напишите сообщение"
              aria-label="Сообщение"
              value={draft}
              readOnly={send.isPending}
              onPaste={onPaste}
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
              disabled={!hasDraft}
            />
          </div>
        </form>
      )}
      {draggingFiles && canAttach && (
        <div className="conversation-drop" role="status">Отпустите файлы, чтобы прикрепить</div>
      )}
      {attachmentsOpen && !denied && (
        <ConversationAttachments token={token} kind={kind} id={id} onClose={() => setAttachmentsOpen(false)} />
      )}
    </div>
  )
}
