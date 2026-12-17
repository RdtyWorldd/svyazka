import { CloseOutlined, DeleteOutlined, PaperClipOutlined, SendOutlined } from '@ant-design/icons'
import { useQueryClient } from '@tanstack/react-query'
import { Button, Checkbox, Input, Popconfirm, Select, message } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { api, errorText, maxAttachmentSize, type Attachment, type User } from './api'
import { usePeople, type Letter } from './mailApi'
import { RequestError } from './ui'
import { MessageAttachments } from './ConversationAttachments'

type Fields = { to: number[]; subject: string; body: string; files: (File | Attachment)[] }
type Props = {
  token: string
  user: User
  draftLetter?: Letter
  original?: Letter
  mode?: 'reply' | 'all' | 'forward'
  close: () => void
  sent: (letter: Letter) => void
}

// Serialize writes and reconcile uploaded files even if the user edits during a request.
function draftSession(token: string, initial: Fields, draft?: Letter) {
  let saved = initial
  let remote = draft
  let pending = Promise.resolve()
  const uploaded = new Map<File, number>()
  const session = {
    fields: initial,
    finished: false,
    dirty: () => saved !== session.fields && !session.finished,
    flush() {
      const write = pending.then(async () => {
        if (!session.dirty()) return remote
        const current = session.fields
        const form = new FormData()
        form.set('subject', current.subject)
        form.set('body', current.body)
        current.to.forEach(id => form.append('to', String(id)))
        const kept = new Set<number>()
        const added: File[] = []
        for (const file of current.files) {
          const id = file instanceof File ? uploaded.get(file) : file.id
          if (id) kept.add(id)
          else if (file instanceof File) {
            added.push(file)
            form.append('files', file)
          }
        }
        remote?.attachments.forEach(a => {
          if (!kept.has(a.id)) form.append('remove_attachment_ids', String(a.id))
        })
        remote = await api<Letter>(remote ? '/mail/drafts/' + remote.id : '/mail/drafts', {
          token, method: remote ? 'PUT' : 'POST', body: form,
        })
        // Existing attachments precede newly inserted ones in the API response.
        const created = remote.attachments.filter(a => !kept.has(a.id))
        added.forEach((file, i) => uploaded.set(file, created[i].id))
        saved = current
        return remote
      })
      pending = write.then(() => {}, () => {})
      return write
    },
    async discard() {
      await pending
      if (remote) await api<void>('/mail/drafts/' + remote.id, { token, method: 'DELETE' })
      session.finished = true
    },
  }
  return session
}

export function MailEditor({ token, user, draftLetter, original, mode, close, sent }: Props) {
  const reply = mode === 'reply' || mode === 'all'
  const people = usePeople(token, !reply)
  const cache = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const [session] = useState(() => draftSession(token, {
    to: draftLetter?.recipients.map(p => p.id) ?? [],
    subject: draftLetter?.subject ?? '', body: draftLetter?.body ?? '',
    files: draftLetter?.attachments ?? [],
  }, draftLetter))
  const [fields, setFields] = useState(session.fields)
  const [selected, select] = useState(original?.attachments.map(a => a.id) ?? [])
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(draftLetter ? 'Черновик сохранён' : '')
  const [error, setError] = useState('')
  const [fileError, setFileError] = useState('')
  const targets = !original ? [] : (original.sender.id === user.id ? original.recipients :
    [original.sender, ...(mode === 'all' ? original.recipients : [])])
    .filter(p => p.id !== user.id && p.status === 'active')

  function update(patch: Partial<Fields>) {
    session.fields = { ...session.fields, ...patch }
    setFields(session.fields)
    setStatus('')
    setError('')
  }

  useEffect(() => {
    if (mode) return
    const warn = (event: BeforeUnloadEvent) => {
      if (session.dirty()) event.preventDefault()
    }
    window.addEventListener('beforeunload', warn)
    return () => {
      window.removeEventListener('beforeunload', warn)
      if (session.dirty()) void session.flush()
        .then(() => cache.invalidateQueries({ queryKey: ['mail'] }))
        .catch(e => void message.error('Не удалось сохранить черновик. ' + errorText(e)))
    }
  }, [session, mode, cache])

  useEffect(() => {
    if (mode || busy || !session.dirty()) return
    const timer = setTimeout(async () => {
      setStatus('Сохранение…')
      try {
        await session.flush()
        if (!session.dirty()) setStatus('Черновик сохранён')
        void cache.invalidateQueries({ queryKey: ['mail'] })
      } catch (e) {
        setStatus('')
        setError('Не удалось сохранить черновик. ' + errorText(e))
      }
    }, 2000)
    return () => clearTimeout(timer)
  }, [fields, session, mode, busy, cache])

  async function submit(action: 'save' | 'delete' | 'send') {
    setError('')
    setBusy(true)
    try {
      if (action === 'delete') {
        await session.discard()
        if (mounted.current) close()
      } else if (original && mode) {
        const form = new FormData()
        if (reply) {
          form.set('body', fields.body)
          form.set('reply_all', String(mode === 'all'))
          fields.files.forEach(file => { if (file instanceof File) form.append('files', file) })
        } else {
          form.set('comment', fields.body)
          fields.to.forEach(id => form.append('to', String(id)))
          selected.forEach(id => form.append('attachment_ids', String(id)))
        }
        const result = await api<Letter>('/mail/messages/' + original.id + (reply ? '/reply' : '/forward'), {
          token, method: 'POST', body: form,
        })
        if (mounted.current) sent(result)
      } else {
        const draft = await session.flush()
        if (action === 'send' && draft) {
          const result = await api<Letter>('/mail/drafts/' + draft.id + '/send', { token, method: 'POST' })
          session.finished = true
          if (mounted.current) sent(result)
        } else if (mounted.current) close()
      }
      void cache.invalidateQueries({ queryKey: ['mail'] })
    } catch (e) {
      if (!mounted.current) { void message.error(errorText(e)); return }
      setError(errorText(e))
      setBusy(false)
    }
  }
  const options = people.data?.filter(p => p.value !== user.id) ?? []
  for (const person of draftLetter?.recipients ?? []) {
    if (!options.some(p => p.value === person.id)) options.push({
      value: person.id, label: person.name, title: person.name, search: person.name,
    })
  }
  const valid = reply ? targets.length > 0 : fields.to.length > 0 && (mode === 'forward' || !!fields.subject.trim())
  return <section className="mail-editor">
    {reply ? <div>Кому: {targets.map(p => p.name).join(', ') || 'Нет активных адресатов'}</div> : <>
      {people.isError && <RequestError error={people.error} retry={() => void people.refetch()} />}
      <Select mode="multiple" showSearch={{ optionFilterProp: 'search' }} options={options}
        optionRender={option => option.data.title} loading={people.isPending} disabled={busy}
        placeholder="Кому" aria-label="Кому" value={fields.to} onChange={to => update({ to })} />
      {original ? <strong>Пересылка · {original.subject}</strong> :
        <Input placeholder="Тема" aria-label="Тема" disabled={busy} value={fields.subject} onChange={e => update({ subject: e.target.value })} />}
    </>}
    <Input.TextArea aria-label="Текст письма" placeholder={reply ? 'Ваш ответ' : original ? 'Комментарий' : 'Текст письма'}
      disabled={busy} autoSize={{ minRows: original ? 4 : 10 }} value={fields.body} onChange={e => update({ body: e.target.value })} />
    {mode === 'forward' && original ? <>
      {original.attachments.map(a => <Checkbox key={a.id} checked={selected.includes(a.id)} disabled={busy}
        onChange={e => select(e.target.checked ? [...selected, a.id] : selected.filter(id => id !== a.id))}>{a.file_name}</Checkbox>)}
      <blockquote className="mail-text">{original.sender.name} · {original.subject}<br />{original.body}</blockquote>
    </> : <>
      <input hidden ref={input} type="file" multiple onChange={e => {
        const files = Array.from(e.target.files ?? [])
        e.target.value = ''
        setFileError(files.some(f => f.size > maxAttachmentSize) ? 'Файлы больше 20 МиБ не добавлены' : '')
        update({ files: [...fields.files, ...files.filter(f => f.size <= maxAttachmentSize)] })
      }} />
      {fields.files.map((file, i) => <div className="mail-file" key={i}>
        {file instanceof File ? <span>{file.name}</span> : <MessageAttachments attachments={[file]} token={token} />}
        <Button type="text" disabled={busy} aria-label="Убрать файл" icon={<CloseOutlined />}
          onClick={() => update({ files: fields.files.filter(f => f !== file) })} />
      </div>)}
    </>}
    {fileError && <span role="alert">{fileError}</span>}
    {error && <span role="alert">{error}</span>}
    <div className="mail-actions">
      <Button type="primary" icon={<SendOutlined />} disabled={busy || !valid} onClick={() => void submit('send')}>Отправить</Button>
      {mode !== 'forward' && <Button disabled={busy} icon={<PaperClipOutlined />} aria-label="Прикрепить файл" onClick={() => input.current?.click()} />}
      {mode ? <Button disabled={busy} onClick={close}>Отмена</Button> : <>
        <Button disabled={busy} onClick={() => void submit('save')}>В черновики</Button>
        <Popconfirm title="Удалить черновик?" onConfirm={() => submit('delete')} okText="Удалить" cancelText="Отмена">
          <Button danger type="text" disabled={busy} aria-label="Удалить черновик" icon={<DeleteOutlined />} />
        </Popconfirm>
        <span role="status">{status}</span>
      </>}
    </div>
  </section>
}
