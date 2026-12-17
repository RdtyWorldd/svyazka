import {
  ArrowLeftOutlined, DeleteOutlined, DownOutlined, EditOutlined, FilterOutlined, InboxOutlined,
  MailOutlined, ReadOutlined, PaperClipOutlined, RollbackOutlined, SearchOutlined, StarFilled, StarOutlined,
} from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Badge, Button, Checkbox, Dropdown, Input, Select, Tooltip, message } from 'antd'
import { useEffect, useState } from 'react'
import { NavLink, useSearchParams } from 'react-router'
import { api, errorText, refreshInterval, type User } from './api'
import { MessageAttachments } from './ConversationAttachments'
import { listTime, timestamp } from './format'
import { folders, usePeople, type Folder, type MailItem, type Letter } from './mailApi'
import { MailEditor } from './MailEditor'
import { Loading, PersonAvatar, Placeholder, RequestError } from './ui'
import './mail.css'

type Props = { token: string; user: User }
type Summary = Record<Folder, { total: number; unread: number }>

export function MailLink({ token }: { token: string }) {
  const count = useQuery({
    queryKey: ['mail', 'unread'],
    queryFn: ({ signal }) => api<{ unread: number }>('/mail/unread-count', { token, signal }),
    refetchInterval: refreshInterval,
  })
  return <NavLink to="/mail" className="rail-link">
    <Badge count={count.data?.unread} size="small" color="#167c77"><MailOutlined /></Badge>
    <span>Почта</span>
  </NavLink>
}

function letterActions(item: MailItem, own: boolean) {
  if (item.folder === 'drafts') return [{ key: 'edit', label: 'Открыть черновик', icon: <EditOutlined /> }]
  if (item.folder === 'trash') return [{ key: 'restore', label: 'Восстановить', icon: <RollbackOutlined /> }]
  const actions = [item.is_starred
    ? { key: 'star', label: 'Убрать из избранного', icon: <StarFilled style={{ color: '#ce850c' }} /> }
    : { key: 'star', label: 'В избранное', icon: <StarOutlined /> }]
  if (!own) actions.push(item.is_read
    ? { key: 'unread', label: 'Отметить непрочитанным', icon: <MailOutlined /> }
    : { key: 'read', label: 'Отметить прочитанным', icon: <ReadOutlined /> })
  actions.push(item.folder === 'archive'
    ? { key: 'unarchive', label: 'Вернуть из архива', icon: <RollbackOutlined /> }
    : { key: 'archive', label: 'В архив', icon: <InboxOutlined /> })
  actions.push({ key: 'trash', label: 'В корзину', icon: <DeleteOutlined /> })
  return actions
}

export function MailWorkspace({ token, user }: Props) {
  const [params, navigate] = useSearchParams()
  const key = params.get('folder') as Folder
  const folder = Object.hasOwn(folders, key) ? key : 'inbox'
  const id = Number(params.get('id')) || 0
  const compose = params.has('new')
  const [text, setText] = useState('')
  const [query, setQuery] = useState('')
  const [filters, setFilters] = useState(false)
  const [sender, setSender] = useState<number>()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [unread, setUnread] = useState(false)
  const [files, setFiles] = useState(false)
  const [limit, setLimit] = useState(50)
  const people = usePeople(token, filters)
  const cache = useQueryClient()
  const refresh = () => void cache.invalidateQueries({ queryKey: ['mail'] })
  useEffect(() => {
    const timer = setTimeout(() => setQuery(text.trim()), 300)
    return () => clearTimeout(timer)
  }, [text])
  const search = new URLSearchParams()
  if (query) search.set('q', query)
  if (sender) search.set('sender_id', String(sender))
  if (from) search.set('date_from', from)
  if (to) search.set('date_to', to)
  if (unread) search.set('is_read', 'false')
  if (files) search.set('has_attachments', 'true')
  const path = search.size ? '/mail/search?' + search : '/mail/messages?folder=' + folder + '&limit=' + limit
  const summary = useQuery({
    queryKey: ['mail', 'folders'],
    queryFn: ({ signal }) => api<Summary>('/mail/folders', { token, signal }),
    refetchInterval: 15000,
  })
  const list = useQuery({
    queryKey: ['mail', path],
    queryFn: ({ signal }) => api<MailItem[]>(path, { token, signal }),
    refetchInterval: search.size ? false : refreshInterval,
  })
  function changeFolder(next: string, selected?: number) {
    setText(''); setQuery(''); setFilters(false); setSender(undefined)
    setFrom(''); setTo(''); setUnread(false); setFiles(false); setLimit(50)
    if (selected) navigate({ folder: next, id: String(selected) }, { replace: true })
    else navigate({ folder: next })
  }
  const close = () => navigate({ folder }, { replace: true })
  const sent = (letter: Letter) => {
    changeFolder('sent', letter.id)
  }
  const action = useMutation({
    mutationFn: ({ item, name }: { item: MailItem; name: string }) =>
      name === 'read' ? api('/mail/messages/' + item.id, { token }) :
        api('/mail/messages/' + item.id + '/' + name, { token, method: name === 'star' && item.is_starred ? 'DELETE' : 'POST' }),
    onSuccess: (_, { name, item }) => {
      if (id === item.id && (name !== 'star' || (folder === 'starred' && item.is_starred))) close()
      refresh()
    },
    onError: error => void message.error(errorText(error)),
  })
  const items = Object.entries(folders).map(([key, label]) => {
    const count = key === 'inbox' ? summary.data?.inbox.unread : key === 'drafts' ? summary.data?.drafts.total : 0
    return { key, label: <span className="mail-option">{label}<Badge color="#167c77" count={count} /></span> }
  })
  const draft = folder === 'drafts' && !params.has('result')
  const props = { token, user, close, sent }
  return <div className={'workspace mail' + (id || compose ? ' workspace--selected' : '')}>
    <aside className="directory" aria-label="Почтовый ящик">
      <header className="directory-header">
        <Dropdown trigger={['click']} menu={{ items, selectedKeys: [folder], onClick: e => changeFolder(e.key) }}>
          <button className="project-title" aria-haspopup="menu"><span>{folders[folder]}</span><DownOutlined /></button>
        </Dropdown>
        <Button type="primary" icon={<EditOutlined />} onClick={() => navigate({ folder, new: '1' })}>Написать</Button>
      </header>
      <div className="mail-tools">
        <Input allowClear prefix={<SearchOutlined />} value={text} onChange={e => setText(e.target.value)}
          aria-label="Поиск по почте" placeholder="Поиск по почте" />
        <Button aria-label="Фильтры" aria-expanded={filters} type={filters ? 'primary' : 'text'}
          icon={<FilterOutlined />} onClick={() => setFilters(!filters)} />
      </div>
      {filters && <div className="mail-filters">
        {people.isError && <RequestError error={people.error} retry={() => void people.refetch()} />}
        <Select allowClear showSearch={{ optionFilterProp: 'search' }} placeholder="Отправитель" options={people.data}
          loading={people.isPending} value={sender} onChange={setSender} />
        <label>С <input type="date" value={from} max={to} onChange={e => setFrom(e.target.value)} /></label>
        <label>По <input type="date" value={to} min={from} onChange={e => setTo(e.target.value)} /></label>
        <Checkbox checked={unread} onChange={e => setUnread(e.target.checked)}>Непрочитанные</Checkbox>
        <Checkbox checked={files} onChange={e => setFiles(e.target.checked)}>С вложениями</Checkbox>
      </div>}
      {!!search.size && <div className="mail-tools">Поиск по почте<Button size="small" onClick={() => changeFolder(folder)}>Сбросить</Button></div>}
      <div className="directory-body" key={folder + search.toString()}>
        {list.isPending && <Loading />}
        {list.isError && <RequestError error={list.error} retry={() => void list.refetch()} />}
        {list.data?.length === 0 && <Placeholder>{search.size ? 'Писем не найдено' : 'Здесь пока нет писем'}</Placeholder>}
        {list.data?.map(item => {
          const own = item.sender.id === user.id
          const person = own ? item.recipients[0] : item.sender
          const more = own && item.recipients.length > 1 ? ' и ещё ' + (item.recipients.length - 1) : ''
          const title = person ? (own ? 'Кому: ' : '') + person.name + more : 'Без адресата'
          const open = () => navigate({ folder, id: String(item.id), ...(search.size ? { result: '1' } : {}) })
          const actions = letterActions(item, own)
          const star = actions.find(entry => entry.key === 'star')
          return <Dropdown key={item.id} trigger={['contextMenu']} menu={{
            items: actions.map(entry => ({ ...entry, danger: entry.key === 'trash' })),
            onClick: ({ key }) => key === 'edit' ? open() : action.mutate({ item, name: key }),
          }}>
            <div className={'mail-row' + (id === item.id ? ' chosen' : '') + (!item.is_read ? ' fresh' : '')}>
              <button type="button" className="directory-row" onClick={open}>
                <PersonAvatar id={person?.id ?? user.id} name={person?.name ?? '?'} size={34} />
                <span className="row-copy">
                  <span className="mail-by"><span className="row-title" title={title}>{title}</span><time>{listTime(item.time)}</time></span>
                  <span className="row-title">{item.has_attachments && <PaperClipOutlined />} {item.subject || 'Без темы'}</span>
                  <span className="row-detail">{item.snippet}</span>
                </span>
              </button>
              {star && <Button className="mail-icon" type="text" title={star.label} aria-label={star.label}
                icon={star.icon} onClick={() => action.mutate({ item, name: star.key })} />}
            </div>
          </Dropdown>
        })}
        {!search.size && list.data && list.data.length < (summary.data?.[folder].total ?? 0) &&
          <Button block onClick={() => setLimit(limit + 50)}>Показать ещё</Button>}
        {!!search.size && list.data?.length === 100 && <Placeholder>Показаны первые 100 писем. Уточните поиск.</Placeholder>}
      </div>
    </aside>
    <main className="conversation mail-main" key={compose ? 'new' : id}>
      {id || compose ? <>
        <header className="conversation-header">
          <Button type="text" aria-label="Назад" icon={<ArrowLeftOutlined />} onClick={close} />
          <h2>{compose ? 'Новое письмо' : draft ? 'Черновик' : params.has('result') ? 'Результаты поиска' : folders[folder]}</h2>
        </header>
        <div className="mail-scroll">
          {compose ? <MailEditor {...props} /> :
            <Reading {...props} id={id} draft={draft} act={(item, name) => action.mutate({ item, name })} />}
        </div>
      </> : <div className="conversation-placeholder"><Placeholder icon={<MailOutlined />}>Выберите письмо</Placeholder></div>}
    </main>
  </div>
}

type ReaderProps = Props & { id: number; draft: boolean; close: () => void; sent: (m: Letter) => void; act: (m: Letter, name: string) => void }

function Reading(props: ReaderProps) {
  const { id, token, draft } = props
  const cache = useQueryClient()
  const detail = useQuery({
    queryKey: ['letter', draft, id], gcTime: 0, staleTime: Infinity,
    queryFn: async ({ signal }) => {
      const m = await api<Letter>((draft ? '/mail/drafts/' : '/mail/messages/') + id, { token, signal })
      if (!draft) void cache.invalidateQueries({ queryKey: ['mail'] })
      return m
    },
  })
  const m = detail.data
  const thread = useQuery({
    queryKey: ['mail', 'thread', m?.thread_id],
    enabled: !!m?.thread_id && m.folder !== 'trash',
    queryFn: ({ signal }) => api<Letter[]>('/mail/threads/' + m?.thread_id, { token, signal }),
    refetchInterval: 10000,
  })
  if (detail.isError) return <RequestError error={detail.error} retry={() => void detail.refetch()} />
  if (!m) return <Loading />
  if (draft) return <MailEditor {...props} draftLetter={m} />
  const letters = m.folder === 'trash' || !thread.data?.some(item => item.id === id) ? [m] : thread.data
  return <>
    <h1>{m.subject}</h1>
    {thread.isError && m.folder !== 'trash' && <RequestError error={thread.error} retry={() => void thread.refetch()} />}
    {letters.map(item => <ThreadLetter {...props} key={item.id} item={item} />)}
  </>
}

function ThreadLetter({ token, user, id, item, act, sent }: ReaderProps & { item: Letter }) {
  const [expanded, expand] = useState(id === item.id)
  const [mode, edit] = useState<'reply' | 'all' | 'forward'>()
  const cache = useQueryClient()
  const own = user.id === item.sender.id
  const trash = item.folder === 'trash'
  const toggle = async () => {
    if (!expanded && !item.is_read) {
      try {
        await api('/mail/messages/' + item.id, { token })
        void cache.invalidateQueries({ queryKey: ['mail'] })
      } catch (error) { void message.error(errorText(error)); return }
    }
    expand(!expanded)
  }
  return <article className="mail-letter">
    <button className="mail-line" aria-expanded={expanded} onClick={toggle}>
      <PersonAvatar id={item.sender.id} name={item.sender.name} size={36} />
      <span className="row-copy">
        <strong>{own ? 'Вы' : item.sender.name}{!item.is_read && ' · Новое'}</strong>
        {expanded ? <span>Кому: {item.recipients.map(p => p.id === user.id ? 'мне' : p.name).join(', ')}</span> :
          <span className="row-detail">{item.snippet || item.subject}</span>}
      </span>
      <time>{timestamp(item.time).toLocaleString('ru', { dateStyle: 'short', timeStyle: 'short' })}</time>
      <DownOutlined rotate={expanded ? 180 : 0} />
    </button>
    {expanded && <>
      <div className="mail-actions">
        {letterActions(item, own).map(({ key, label, icon }) =>
          <Tooltip key={key} title={label}>
            <Button className="mail-icon" type="text" aria-label={label} icon={icon} onClick={() => {
              if (key === 'unread' && id !== item.id) expand(false)
              act(item, key)
            }}>{trash ? label : null}</Button>
          </Tooltip>
        )}
      </div>
      <div className="mail-text">{item.body}</div>
      {!!item.attachments.length && <MessageAttachments attachments={item.attachments} token={token} />}
      {!trash && !mode && <div className="mail-actions">
        <Button type="primary" onClick={() => edit('reply')}>Ответить</Button>
        {!own && item.recipients.length > 1 && <Button onClick={() => edit('all')}>Ответить всем</Button>}
        <Button onClick={() => edit('forward')}>Переслать</Button>
      </div>}
    </>}
    {mode && <div hidden={!expanded}>
      <MailEditor token={token} user={user} original={item} mode={mode} close={() => edit(undefined)} sent={sent} />
    </div>}
  </article>
}
