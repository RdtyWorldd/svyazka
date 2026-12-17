import { ArrowLeftOutlined, PlusOutlined, ProjectOutlined } from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Segmented } from 'antd'
import { useState } from 'react'
import { Link, NavLink, useNavigate, useSearchParams } from 'react-router'

import { api, ApiError, refreshInterval, type Project, type Task, type TaskDetail, type User } from './api'
import { TaskDetails, TaskStatusBadge } from './TaskDetails'
import { CreateTaskDialog } from './TaskForms'
import { Loading, Placeholder, RequestError } from './ui'
import './task-styles.css'

const filters = [
  { value: 'all', label: 'Все' },
  { value: 'mine', label: 'Мои' },
  { value: 'review', label: 'На проверке' },
] as const

const statusOrder: Record<Task['status'], number> = { in_review: 0, in_progress: 1, paused: 2, completed: 3, archived: 4 }

export function ProjectTasks({ projectId, taskId, token, user }: {
  projectId: number
  taskId: number | null
  token: string
  user: User
}) {
  const [createOpen, setCreateOpen] = useState(false)
  const [search, setSearch] = useSearchParams()
  const navigate = useNavigate()
  const cache = useQueryClient()
  const listKey = ['project-tasks', projectId]
  const detailKey = ['task', projectId, taskId]
  const projectPath = `/projects/${projectId}`
  const listPath = `${projectPath}/tasks`
  const filter = filters.find(({ value }) => value === search.get('filter'))?.value ?? 'all'
  const query = filter === 'all' ? '' : `?filter=${filter}`
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: ({ signal }) => api<Project[]>('/projects', { token, signal }),
    refetchInterval: refreshInterval,
  })
  const projectDenied = projects.error instanceof ApiError && [401, 403, 404].includes(projects.error.status)
  const project = projectDenied ? undefined : projects.data?.find(({ id }) => id === projectId)
  const tasks = useQuery({
    queryKey: listKey,
    queryFn: ({ signal }) => api<Task[]>(`/projects/${projectId}/tasks`, { token, signal }),
    enabled: Boolean(project),
    refetchInterval: refreshInterval,
  })
  const details = useQuery({
    queryKey: detailKey,
    queryFn: async ({ signal }) => {
      const task = await api<TaskDetail>(`/tasks/${taskId}`, { token, signal })
      if (task.project_id !== projectId) throw new ApiError('Задача недоступна в этом проекте', 404)
      return task
    },
    enabled: Boolean(project && taskId),
    refetchInterval: refreshInterval,
  })
  const listDenied = tasks.error instanceof ApiError && [401, 403, 404].includes(tasks.error.status)
  const detailDenied = details.error instanceof ApiError && [401, 403, 404].includes(details.error.status)
  const canCreate = project?.status === 'active' && project.manager_id === user.id
  const assignedToMe = (task: Task) => task.assignees.some(({ user_id }) => user_id === user.id)
  const visibleTasks = listDenied ? undefined : tasks.data
  const listed = visibleTasks?.filter((task) => (
    filter === 'all' || (filter === 'mine' && assignedToMe(task)) || (filter === 'review' && task.status === 'in_review')
  )).sort((a, b) => statusOrder[a.status] - statusOrder[b.status] || b.id - a.id)

  function refreshTask() {
    void cache.invalidateQueries({ queryKey: listKey })
    void cache.invalidateQueries({ queryKey: detailKey })
  }

  async function saveTask(task: Task | TaskDetail) {
    const updatedKey = ['task', projectId, task.id]
    await Promise.all([cache.cancelQueries({ queryKey: listKey }), cache.cancelQueries({ queryKey: updatedKey })])
    cache.setQueryData<Task[]>(listKey, (items) => items && [...items.filter(({ id }) => id !== task.id), task])
    cache.setQueryData<TaskDetail>(updatedKey, (previous) => {
      if ('attachments' in task) return task
      return previous && { ...previous, ...task }
    })
    void cache.invalidateQueries({ queryKey: listKey })
    void cache.invalidateQueries({ queryKey: updatedKey })
  }

  return (
    <div className={`workspace workspace--tasks${taskId ? ' workspace--selected' : ''}`}>
      <aside className="directory" aria-label="Задачи проекта">
        <header className="directory-header task-directory-header">
          <Link className="directory-back" to={projectPath} aria-label="К темам проекта" title="К темам проекта"><ArrowLeftOutlined aria-hidden="true" /></Link>
          <div className="task-directory-title">
            {project && <span>{project.name}</span>}
            <h1>Задачи</h1>
          </div>
          {canCreate && (
            <Button className="directory-create-topic" type="primary" icon={<PlusOutlined aria-hidden="true" />} aria-label="Новая задача"
              title="Новая задача" onClick={() => setCreateOpen(true)} />
          )}
        </header>
        {Boolean(visibleTasks?.length) && project && (
          <div className="task-filters">
            <Segmented
              block options={[...filters]} value={filter} aria-label="Фильтр задач"
              onChange={(value) => setSearch(value === 'all' ? {} : { filter: value }, { replace: true })}
            />
          </div>
        )}
        <div className="directory-body">
          {(projects.isPending || (project && tasks.isPending)) && <Loading />}
          {projects.isError && <RequestError error={projects.error} retry={() => void projects.refetch()} />}
          {project && tasks.isError && <RequestError error={tasks.error} retry={() => void tasks.refetch()} />}
          {projects.isSuccess && !project && <Placeholder>Проект недоступен</Placeholder>}
          {project && listed?.length === 0 && (
            <Placeholder icon={<ProjectOutlined />}>{visibleTasks?.length ? 'По этому фильтру задач нет' : 'Задач пока нет'}</Placeholder>
          )}
          {project && listed?.map((task) => (
            <NavLink key={task.id} className="directory-row task-list-row" to={`${listPath}/${task.id}${query}`} end>
              <span className="row-title">{task.name}</span>
              <span className="task-list-meta">
                <span>#{task.id}</span>
                <TaskStatusBadge status={task.status} />
                {assignedToMe(task) && <span>Вы исполнитель</span>}
              </span>
            </NavLink>
          ))}
        </div>
      </aside>
      <main className="conversation task-page" aria-label="Страница задачи" key={taskId ?? 'list'}>
        {taskId ? (
          <div className="task-content">
            {project && details.data && !detailDenied && (
              <TaskDetails task={details.data} project={project} token={token} user={user} backPath={listPath + query}
                onTaskChanged={saveTask} refreshTask={refreshTask} />
            )}
            {(!project || !details.data || detailDenied) && (
              <div className="task-unavailable">
                <Link className="task-mobile-back" to={listPath + query}><ArrowLeftOutlined aria-hidden="true" /> К задачам проекта</Link>
                {(projects.isPending || (project && details.isPending)) && <Loading />}
                {projects.isError && !project && <RequestError error={projects.error} retry={() => void projects.refetch()} />}
                {projects.isSuccess && !project && <Placeholder>Проект недоступен</Placeholder>}
                {project && details.isError && <RequestError error={details.error} retry={() => void details.refetch()} />}
              </div>
            )}
            {project && details.data && details.isError && !detailDenied && (
              <RequestError error={details.error} retry={() => void details.refetch()} />
            )}
          </div>
        ) : (
          <div className="conversation-placeholder"><Placeholder icon={<ProjectOutlined />}>Выберите задачу</Placeholder></div>
        )}
      </main>
      {createOpen && canCreate && (
        <CreateTaskDialog project={project} token={token} onClose={() => setCreateOpen(false)}
          onCreated={async (task) => {
            await saveTask(task)
            setCreateOpen(false)
            navigate(`${listPath}/${task.id}`)
          }} />
      )}
    </div>
  )
}
