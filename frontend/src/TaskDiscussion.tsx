import { PlusOutlined } from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from 'antd'
import { useState } from 'react'

import { api, ApiError, refreshInterval, type Message, type TaskComment, type TaskNote } from './api'
import { MessageAttachments } from './ConversationAttachments'
import { dayLabel, messageTime, timestamp } from './format'
import { TaskMessageForm } from './TaskForms'
import { Loading, PersonAvatar, RequestError } from './ui'

export function TaskPostHeader({ author, userId, createdAt }: { author: string; userId: number; createdAt: string }) {
  const date = timestamp(createdAt)
  return (
    <div className="task-post-header">
      <PersonAvatar id={userId} name={author} size={29} />
      <strong>{author}</strong>
      <time dateTime={date.toISOString()}>{dayLabel(date)}, {messageTime(date)}</time>
    </div>
  )
}

function TaskPostContent({ post, token }: { post: Message; token: string }) {
  return (
    <>
      <TaskPostHeader author={post.sender_name ?? `Пользователь #${post.sender_id}`} userId={post.sender_id} createdAt={post.created_at} />
      <div className="task-post-content">
        {post.text && <p className="task-prose">{post.text}</p>}
        {!!post.attachments.length && <MessageAttachments attachments={post.attachments} token={token} />}
      </div>
    </>
  )
}

function countComments(count: number) {
  const last = count % 10
  const lastTwo = count % 100
  if (last === 1 && lastTwo !== 11) return `${count} комментарий`
  if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return `${count} комментария`
  return `${count} комментариев`
}

function TaskNoteCard({ note, token, canWrite, onComment }: {
  note: TaskNote
  token: string
  canWrite: boolean
  onComment: (comment: TaskComment) => Promise<void>
}) {
  const [replying, setReplying] = useState(false)
  const [threadOpen, setThreadOpen] = useState(false)

  return (
    <article className="task-note">
      <TaskPostContent post={note} token={token} />
      {(note.comments.length > 0 || canWrite) && (
        <div className="task-thread">
          {!!note.comments.length && (
            <details open={threadOpen} onToggle={(event) => setThreadOpen(event.currentTarget.open)}>
              <summary>{countComments(note.comments.length)}</summary>
              <div className="task-comments">
                {note.comments.map((comment) => (
                  <article className="task-comment" key={comment.id}><TaskPostContent post={comment} token={token} /></article>
                ))}
              </div>
            </details>
          )}
          {canWrite && (replying ? (
            <TaskMessageForm<TaskComment>
              token={token}
              path={`/notes/${note.id}/comments`}
              label="Комментарий"
              submitLabel="Отправить комментарий"
              onCancel={() => setReplying(false)}
              onSaved={async (comment) => {
                await onComment(comment)
                setThreadOpen(true)
                setReplying(false)
              }}
            />
          ) : <Button type="link" onClick={() => setReplying(true)}>Ответить</Button>)}
        </div>
      )}
    </article>
  )
}

export function TaskDiscussion({ taskId, token, canWrite }: { taskId: number; token: string; canWrite: boolean }) {
  const [composing, setComposing] = useState(false)
  const cache = useQueryClient()
  const queryKey = ['task-notes', taskId]
  const path = `/tasks/${taskId}/notes`
  const notes = useQuery({
    queryKey,
    queryFn: ({ signal }) => api<TaskNote[]>(path, { token, signal }),
    refetchInterval: refreshInterval,
  })
  const denied = notes.error instanceof ApiError && [401, 403, 404].includes(notes.error.status)
  const writable = canWrite && !denied && Boolean(notes.data)

  async function addNote(note: TaskNote) {
    await cache.cancelQueries({ queryKey })
    cache.setQueryData<TaskNote[]>(queryKey, (items = []) => [...items.filter(({ id }) => id !== note.id), note])
    setComposing(false)
    void cache.invalidateQueries({ queryKey })
  }

  async function addComment(comment: TaskComment) {
    await cache.cancelQueries({ queryKey })
    cache.setQueryData<TaskNote[]>(queryKey, (items) => items?.map((note) => (
      note.id === comment.note_id
        ? { ...note, comments: [...note.comments.filter(({ id }) => id !== comment.id), comment] }
        : note
    )))
    void cache.invalidateQueries({ queryKey })
  }

  return (
    <section className="task-discussion" aria-label="Обсуждение">
      <header className="task-section-heading">
        <h3>Обсуждение</h3>
        {writable && !composing && <Button icon={<PlusOutlined aria-hidden="true" />} onClick={() => setComposing(true)}>Добавить замечание</Button>}
      </header>
      {notes.isPending && <Loading />}
      {notes.isError && <RequestError error={notes.error} retry={() => void notes.refetch()} />}
      {!denied && notes.data?.length === 0 && !composing && <p className="task-muted">Замечаний пока нет.</p>}
      {!denied && notes.data?.map((note) => (
        <TaskNoteCard key={note.id} note={note} token={token} canWrite={writable} onComment={addComment} />
      ))}
      {writable && composing && (
        <TaskMessageForm<TaskNote> token={token} path={path} label="Замечание" submitLabel="Опубликовать"
          onCancel={() => setComposing(false)} onSaved={addNote} />
      )}
    </section>
  )
}
