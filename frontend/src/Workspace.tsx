import { Counter, Mute, NotificationCenter, useViewed } from './Notifications'
import {
  ArrowLeftOutlined, FolderOutlined, InfoCircleOutlined, LinkOutlined, LogoutOutlined, MessageOutlined, PlusOutlined, ProjectOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Tooltip } from 'antd'
import { lazy, Suspense, useState } from 'react'
import { Link, Navigate, NavLink, useNavigate, useParams, useSearchParams } from 'react-router'

import { api, type Chat, type Project, type Topic, type User } from './api'
import { MailLink, MailWorkspace } from './Mail'
import { Conversation } from './Conversation'
import { initials, listTime, timestamp, userName } from './format'
import { ProjectTasks } from './ProjectTasks'
import { ProjectTopicRow } from './ProjectTopicRow'
import { ArchiveTopicDialog, ChatPicker, ProjectDialog, ProjectMembersDialog, TopicDialog } from './WorkspaceDialogs'
import { Loading, PersonAvatar, Placeholder, RequestError } from './ui'

interface WorkspaceProps {
  token: string
  user: User
  onLogout: () => void
  taskSection?: boolean
  adminSection?: boolean
}

const AdminWorkspace = lazy(() => import('./Admin').then((module) => ({ default: module.AdminWorkspace })))

const roleTitles = { executor: 'Исполнитель', manager: 'Менеджер', admin: 'Администратор' }

function parseId(value: string | undefined) {
  if (!value || !/^[1-9]\d*$/.test(value)) return null
  const id = Number(value)
  return Number.isSafeInteger(id) ? id : null
}

export function Workspace({ token, user, onLogout, taskSection = false, adminSection = false }: WorkspaceProps) {
  const { section, itemId, topicId, taskId, tab } = useParams()
  const item = parseId(itemId)
  const topic = parseId(topicId)
  const task = parseId(taskId)
  const isMessages = section === 'messages' && !topicId
  const isMail = section === 'mail' && !itemId
  const isProjects = (section === 'projects' || taskSection) && user.role !== 'admin'
  // Раздел виден только администратору; права всё равно проверяются сервером на каждом запросе
  const isAdmin = adminSection && user.role === 'admin'

  if ((!isMessages && !isProjects && !isMail && !isAdmin) || (itemId && !item) || (topicId && !topic) || (taskId && !task)) {
    return <Navigate to="/messages" replace />
  }

  return (
    <div className="app-shell">
      <nav className="rail" aria-label="Разделы">
        <Link to="/messages" className="brand-mark" aria-label="Связка"><LinkOutlined /></Link>
        <div className="rail-links">
          <NavLink to="/messages" className="rail-link"><Counter scope="chats"><MessageOutlined aria-hidden="true" /></Counter><span>Сообщения</span></NavLink>
          <MailLink token={token} />
          {user.role !== 'admin' && <NavLink to="/projects" className="rail-link"><Counter scope="projects"><FolderOutlined aria-hidden="true" /></Counter><span>Проекты</span></NavLink>}
          {user.role === 'admin' && (
            <NavLink to="/admin" className="rail-link" title="Администрирование" aria-label="Администрирование">
              <SafetyCertificateOutlined aria-hidden="true" /><span>Админ</span>
            </NavLink>
          )}
        </div>
        <div className="rail-account">
          <NotificationCenter />
          <Tooltip title={`${userName(user)} · ${roleTitles[user.role]}`}>
            <div className="rail-user" aria-label={`${userName(user)} · ${roleTitles[user.role]}`}>
              <PersonAvatar id={user.id} name={userName(user)} size={34} />
            </div>
          </Tooltip>
          <Button type="text" className="logout-button" icon={<LogoutOutlined />} aria-label="Выйти" onClick={onLogout} />
        </div>
      </nav>
      {isMail && <MailWorkspace token={token} user={user} />}
      {isAdmin && (
        <Suspense fallback={<Loading />}>
          <AdminWorkspace token={token} user={user} tab={tab} />
        </Suspense>
      )}
      {isMessages && <ChatsWorkspace chatId={item} token={token} user={user} />}
      {taskSection && item && <ProjectTasks key={item} projectId={item} taskId={task} token={token} user={user} />}
      {isProjects && !taskSection && (
        <ProjectsWorkspace key={item ?? 'projects'} projectId={item} topicId={topic} token={token} user={user} />
      )}
    </div>
  )
}

type PaneProps = Pick<WorkspaceProps, 'token' | 'user'>

function ChatsWorkspace({ chatId, token, user }: PaneProps & { chatId: number | null }) {
  const [pickerOpen, setPickerOpen] = useState(false)
  const navigate = useNavigate()
  const cache = useQueryClient()
  const chats = useQuery({
    queryKey: ['chats'],
    queryFn: ({ signal }) => api<Chat[]>('/chats', { token, signal }),
  })
  const selected = chats.data?.find((chat) => chat.id === chatId)

  return (
    <div className={`workspace${chatId ? ' workspace--selected' : ''}`}>
      <aside className="directory" aria-label="Личные чаты">
        <header className="directory-header">
          <h1>Сообщения</h1>
          <Button type="primary" icon={<PlusOutlined aria-hidden="true" />} onClick={() => setPickerOpen(true)}>Новый чат</Button>
        </header>
        <div className="directory-body">
          {chats.isPending && <Loading />}
          {chats.isError && <RequestError error={chats.error} retry={() => void chats.refetch()} />}
          {chats.data?.length === 0 && <Placeholder>Вы ещё не отправляли мгновенные сообщения</Placeholder>}
          {chats.data?.map((chat) => (
            <NavLink key={chat.id} to={`/messages/${chat.id}`} className="directory-row" end>
              <PersonAvatar id={chat.peer.id} name={chat.peer.name} />
              <span className="row-copy">
                <span className="row-title">{chat.peer.name}</span>
                <span className="row-detail">
                  {chat.last_message?.sender_id === user.id && 'Вы: '}
                  {chat.last_message?.text || (chat.last_message?.has_attachments ? 'Вложение' : 'Сообщений пока нет')}
                </span>
              </span>
              <Counter scope={`chat:${chat.id}`} />
              {chat.last_message && (
                <time className="row-time" dateTime={timestamp(chat.last_message.created_at).toISOString()}>
                  {listTime(chat.last_message.created_at)}
                </time>
              )}
            </NavLink>
          ))}
        </div>
      </aside>
      <main className="conversation" aria-label="Переписка">
        {selected ? (
          <Conversation
            key={selected.id}
            token={token}
            userId={user.id}
            kind="chats"
            id={selected.id}
            title={selected.peer.name}
            icon={<PersonAvatar id={selected.peer.id} name={selected.peer.name} size={38} />}
            readOnly={selected.peer.status === 'blocked' ? 'Собеседник заблокирован. История доступна для чтения.' : undefined}
            onBack={() => navigate('/messages')}
          />
        ) : (
          <ConversationPlaceholder
            loading={Boolean(chatId) && chats.isPending}
            onBack={chatId ? () => navigate('/messages') : undefined}
          >{chatId ? 'Диалог недоступен' : 'Выберите чат'}</ConversationPlaceholder>
        )}
      </main>
      {pickerOpen && (
        <ChatPicker
          token={token}
          userId={user.id}
          onClose={() => setPickerOpen(false)}
          onOpen={async (id) => {
            setPickerOpen(false)
            await cache.invalidateQueries({ queryKey: ['chats'] })
            navigate(`/messages/${id}`)
          }}
        />
      )}
    </div>
  )
}

function ProjectsWorkspace({ projectId, topicId, token, user }: PaneProps & { projectId: number | null; topicId: number | null }) {
  const [projectDialogOpen, setProjectDialogOpen] = useState(false)
  const [topicDialogOpen, setTopicDialogOpen] = useState(false)
  const [rosterOpen, setRosterOpen] = useState(false)
  const [topicToArchive, setTopicToArchive] = useState<Topic | null>(null)
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const cache = useQueryClient()
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: ({ signal }) => api<Project[]>('/projects', { token, signal }),
  })
  const project = projects.data?.find((item) => item.id === projectId)
  const topicsKey = ['topics', projectId]
  const topics = useQuery({
    queryKey: topicsKey,
    queryFn: ({ signal }) => api<Topic[]>(`/projects/${projectId}/discussions`, { token, signal }),
    enabled: Boolean(project),
  })
  const projectPath = project ? `/projects/${project.id}` : '/projects'
  const archiveTopics = topics.data?.filter(({ status }) => status === 'archived')
  const inArchive = Boolean(project && searchParams.get('archive') === '1' && (archiveTopics === undefined || archiveTopics.length))
  const listedTopics = inArchive ? archiveTopics : topics.data?.filter(({ status }) => status === 'active')
  const selected = project && topics.data?.find((item) => item.id === topicId && (!inArchive || item.status === 'archived'))
  const projectUnavailable = Boolean(projectId && !project && projects.data)
  useViewed(project ? 'project:' + project.id : undefined)
  const archivePath = `${projectPath}?archive=1`
  const topicListPath = inArchive ? archivePath : projectPath
  const canCreateProject = user.role === 'manager' && !projectId
  const canManageProject = project?.manager_id === user.id && project.status === 'active'
  const archived = project?.status === 'archived' || selected?.status === 'archived'

  return (
    <div className={`workspace${topicId ? ' workspace--selected' : ''}`}>
      <aside className="directory" aria-label={inArchive ? 'Архив тем' : project ? 'Темы проекта' : 'Проекты'}>
        <header className="directory-header">
          {projectId && (
            <Link className="directory-back" to={inArchive ? projectPath : '/projects'} aria-label="Назад" title="Назад">
              <ArrowLeftOutlined aria-hidden="true" />
            </Link>
          )}
          <h1>
            {project ? (
              <button type="button" className="project-title" aria-haspopup="dialog" title="Состав проекта" onClick={() => setRosterOpen(true)}>
                <span>{project.name}</span>
                <InfoCircleOutlined aria-hidden="true" />
              </button>
            ) : 'Проекты'}
          </h1>
          {project && <Mute scope={`project:${project.id}`} />}
          {canCreateProject && <Button type="primary" icon={<PlusOutlined aria-hidden="true" />} onClick={() => setProjectDialogOpen(true)}>Новый проект</Button>}
          {canManageProject && !inArchive && (
            <Button
              className="directory-create-topic"
              type="primary"
              icon={<PlusOutlined aria-hidden="true" />}
              aria-label="Новая тема"
              title="Новая тема"
              onClick={() => setTopicDialogOpen(true)}
            />
          )}
        </header>
        <div className="directory-body">
          {projects.isPending && <Loading />}
          {projects.isError && <RequestError error={projects.error} retry={() => void projects.refetch()} />}
          {projectUnavailable && !topicId && <Placeholder>Проект недоступен</Placeholder>}
          {!projectId && projects.data?.length === 0 && <Placeholder>Вы не являетесь участником проектов</Placeholder>}
          {!projectId && projects.data?.map((item) => (
            <Link key={item.id} className="directory-row" to={`/projects/${item.id}`}>
              <span className="project-icon" aria-hidden="true">{initials(item.name) || <FolderOutlined />}</span>
              <span className="row-copy">
                <span className="row-title">{item.name}</span>
                {item.status === 'archived' && <span className="row-detail">Архив</span>}
              </span>
              <Counter scope={`project:${item.id}`} />
            </Link>
          ))}
          {project && (
            <>
              {inArchive ? <h2 className="topic-archive-heading">Архив</h2> : (
                <>
                  <Link to={`${projectPath}/tasks`} className="directory-row directory-row--tasks">
                    <span className="topic-icon" aria-hidden="true"><ProjectOutlined /></span>
                    <span className="row-title">Задачи</span><Counter scope={`tasks:${project.id}`} />
                  </Link>
                  {Boolean(archiveTopics?.length) && (
                    <Link className="directory-row" to={archivePath}>
                      <span className="topic-icon" aria-hidden="true"><FolderOutlined /></span>
                      <span className="row-title">Архив</span><Counter scope={`archive:${project.id}`} />
                    </Link>
                  )}
                </>
              )}
              {topics.isPending && <Loading />}
              {topics.isError && <RequestError error={topics.error} retry={() => void topics.refetch()} />}
              {listedTopics?.length === 0 && <Placeholder>Активных тем пока нет</Placeholder>}
              {listedTopics?.map((item) => (
                <ProjectTopicRow
                  key={item.id}
                  topicId={item.id}
                  name={item.name}
                  to={`${projectPath}/${item.id}${inArchive ? '?archive=1' : ''}`}
                  onArchive={canManageProject && !inArchive ? () => setTopicToArchive(item) : undefined}
                />
              ))}
            </>
          )}
        </div>
      </aside>
      <main className="conversation" aria-label="Переписка">
        {selected ? (
          <Conversation
            key={selected.id}
            token={token}
            userId={user.id}
            kind="discussions"
            id={selected.id}
            title={selected.name}
            subtitle={project?.name}
            icon={<span className="topic-icon" aria-hidden="true"><MessageOutlined /></span>}
            readOnly={archived ? 'Переписка в архиве и доступна для чтения.' : undefined}
            onBack={() => navigate(topicListPath)}
          />
        ) : (
          <ConversationPlaceholder
            loading={Boolean(topicId) && (projects.isPending || (Boolean(project) && topics.isPending))}
            onBack={topicId ? () => navigate(topicListPath) : undefined}
          >{topicId && projectUnavailable ? 'Проект недоступен' : topicId ? 'Тема недоступна' : project ? 'Выберите тему обсуждения' : 'Выберите проект'}</ConversationPlaceholder>
        )}
      </main>
      {projectDialogOpen && canCreateProject && (
        <ProjectDialog
          token={token}
          userId={user.id}
          onClose={() => setProjectDialogOpen(false)}
          onCreated={async (item) => {
            await cache.cancelQueries({ queryKey: ['projects'] })
            cache.setQueryData<Project[]>(['projects'], (items = []) => [...items.filter((entry) => entry.id !== item.id), item])
            setProjectDialogOpen(false)
            navigate(`/projects/${item.id}`)
            void cache.invalidateQueries({ queryKey: ['projects'] })
          }}
        />
      )}
      {rosterOpen && project && (
        <ProjectMembersDialog token={token} project={project} canManage={canManageProject} onClose={() => setRosterOpen(false)} />
      )}
      {topicDialogOpen && project && canManageProject && !inArchive && (
        <TopicDialog
          token={token}
          projectId={project.id}
          onClose={() => setTopicDialogOpen(false)}
          onCreated={async (item) => {
            setTopicDialogOpen(false)
            await cache.invalidateQueries({ queryKey: ['topics', item.project_id] })
            navigate(`/projects/${item.project_id}/${item.id}`)
          }}
        />
      )}
      {topicToArchive && canManageProject && (
        <ArchiveTopicDialog
          token={token}
          topic={topicToArchive}
          onClose={() => setTopicToArchive(null)}
          onArchived={async (archivedTopic) => {
            await cache.cancelQueries({ queryKey: topicsKey })
            cache.setQueryData<Topic[]>(topicsKey, (items) => items?.map((item) => item.id === archivedTopic.id ? archivedTopic : item))
            setTopicToArchive(null)
            void cache.invalidateQueries({ queryKey: topicsKey })
          }}
        />
      )}
    </div>
  )
}

function ConversationPlaceholder({ loading, onBack, children }: { loading: boolean; onBack?: () => void; children: string }) {
  return (
    <>
      {onBack && <div className="placeholder-back"><Button type="text" onClick={onBack}>Назад</Button></div>}
      <div className="conversation-placeholder">
        {loading ? <Loading /> : <Placeholder icon={<MessageOutlined />}>{children}</Placeholder>}
      </div>
    </>
  )
}
