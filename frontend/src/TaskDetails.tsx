import { Mute, useViewed } from './Notifications'
import { ArrowLeftOutlined, CheckOutlined, EditOutlined, FolderOutlined, PauseOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Popconfirm } from 'antd'
import { useState } from 'react'
import { Link } from 'react-router'

import { api, ApiError, type Project, type Task, type TaskDetail, type TaskReport, type TaskStatus, type User } from './api'
import { MessageAttachments } from './ConversationAttachments'
import { TaskDiscussion, TaskPostHeader } from './TaskDiscussion'
import { TaskAssigneesDialog, TaskMessageForm } from './TaskForms'
import { Loading, PersonAvatar, RequestError } from './ui'

const taskStatusLabels: Record<TaskStatus, string> = {
  in_progress: 'В работе',
  in_review: 'На проверке',
  paused: 'На паузе',
  completed: 'Выполнена',
  archived: 'В архиве',
}

export function TaskStatusBadge({ status }: { status: TaskStatus }) {
  return <span className={`task-status task-status--${status}`}>{taskStatusLabels[status]}</span>
}

type TaskAction = { ready: boolean } | { status: 'in_progress' | 'paused' | 'archived' }

interface TaskDetailsProps {
  task: TaskDetail
  project: Project
  token: string
  user: User
  backPath: string
  onTaskChanged: (task: Task) => Promise<void>
  refreshTask: () => void
}

export function TaskDetails({ task, project, token, user, backPath, onTaskChanged, refreshTask }: TaskDetailsProps) {
  const [editingAssignees, setEditingAssignees] = useState(false)
  const [writingReport, setWritingReport] = useState(false)
  const cache = useQueryClient()
  useViewed(`task:${task.id}`)
  const taskPath = `/tasks/${task.id}`
  const reportKey = ['task-report', task.id]
  const report = useQuery({
    queryKey: reportKey,
    queryFn: ({ signal }) => api<TaskReport>(`${taskPath}/report`, { token, signal }),
    enabled: task.status === 'completed',
    staleTime: Infinity,
  })
  const update = useMutation({
    mutationFn: (action: TaskAction) => 'ready' in action
      ? api<Task>(`${taskPath}/ready`, { token, method: action.ready ? 'POST' : 'DELETE' })
      : api<Task>(`${taskPath}/status`, { token, method: 'POST', json: action }),
    onSuccess: onTaskChanged,
    onError: (error) => { if (error instanceof ApiError && [403, 404, 409].includes(error.status)) refreshTask() },
  })
  const editable = project.status === 'active' && task.status !== 'completed' && task.status !== 'archived'
  const canManage = editable && project.manager_id === user.id
  const assignee = task.assignees.find(({ user_id }) => user_id === user.id)
  const canWrite = editable && (canManage || Boolean(assignee && !assignee.blocked))
  const canConfirm = editable && task.status === 'in_progress' && Boolean(assignee && !assignee.blocked)
  const canAssign = canManage && task.status !== 'in_review'
  const showReportForm = canManage && task.status === 'in_review' && writingReport
  const readyCount = task.assignees.filter(({ ready }) => ready).length
  const assigneeCount = task.assignees.length
  const reportDenied = report.error instanceof ApiError && [401, 403, 404].includes(report.error.status)

  async function complete(saved: TaskReport) {
    cache.setQueryData(reportKey, saved)
    setWritingReport(false)
    await onTaskChanged({ ...task, status: 'completed' })
  }

  return (
    <>
      <header className="task-header">
        <Link className="task-mobile-back" to={backPath}><ArrowLeftOutlined aria-hidden="true" /> К задачам проекта</Link>
        <nav className="task-breadcrumb" aria-label="Навигация по проекту">
          <Link to={`/projects/${project.id}`}>{project.name}</Link>
          <span aria-hidden="true">/</span>
          <Link to={backPath}>Задачи</Link>
        </nav>
        <div className="task-title"><h2>{task.name}</h2><span>#{task.id}</span></div>
        <div className="task-header-state" aria-live="polite">
          <TaskStatusBadge status={task.status} />
          <Mute scope={`task:${task.id}`} />
          {project.status === 'archived' && <span className="task-muted">Проект в архиве</span>}
        </div>
      </header>
      <div className="task-details-grid">
        <aside className="task-tray" aria-label="Исполнители и готовность">
          <div className="task-tray-heading">
            <h3>Исполнители</h3>
            {canAssign && (
              <Button type="text" size="small" icon={<EditOutlined aria-hidden="true" />} aria-label="Изменить исполнителей"
                title="Изменить исполнителей" disabled={update.isPending} onClick={() => setEditingAssignees(true)} />
            )}
          </div>
          <p className="task-muted" aria-live="polite">{readyCount} из {assigneeCount} подтвердили</p>
          {!!assigneeCount && <progress className="task-readiness" aria-label="Подтверждения готовности" value={readyCount} max={assigneeCount} />}
          <ul className="task-people">
            {task.assignees.map((person) => (
              <li key={person.user_id}>
                <PersonAvatar id={person.user_id} name={person.name} size={31} />
                <div>
                  <strong>{person.name}{person.user_id === user.id && <span className="task-muted"> · вы</span>}</strong>
                  <div className={person.ready ? 'task-person-ready' : 'task-muted'}>
                    {person.ready ? <><CheckOutlined aria-hidden="true" /> Готовность подтверждена</> : 'Ожидает подтверждения'}
                    {person.blocked && <span className="task-person-blocked">Аккаунт заблокирован</span>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
          {canConfirm && (
            <>
              <Button block type={assignee?.ready ? 'default' : 'primary'} loading={update.isPending}
                onClick={() => update.mutate({ ready: !assignee?.ready })}>
                {assignee?.ready ? 'Отозвать подтверждение' : 'Подтвердить готовность'}
              </Button>
              <p className="task-muted">После всех подтверждений задача перейдёт на проверку.</p>
            </>
          )}
          {task.status === 'in_review' && <p className="task-muted">Все подтвердили готовность. Ожидается решение менеджера.</p>}
          {canManage && (
            <div className="task-tray-actions">
              {task.status === 'in_review' && (
                <>
                  <Button type="primary" icon={<CheckOutlined aria-hidden="true" />} disabled={update.isPending || writingReport}
                    onClick={() => setWritingReport(true)}>Принять с отчётом</Button>
                  <Popconfirm title="Вернуть задачу на доработку?" description="Подтверждения готовности будут сброшены."
                    okText="Вернуть" cancelText="Отмена" onConfirm={() => update.mutateAsync({ status: 'in_progress' }).catch(() => undefined)}>
                    <Button disabled={update.isPending || writingReport}>Вернуть в работу</Button>
                  </Popconfirm>
                </>
              )}
              {task.status === 'in_progress' && (
                <Button icon={<PauseOutlined aria-hidden="true" />} loading={update.isPending} onClick={() => update.mutate({ status: 'paused' })}>Поставить на паузу</Button>
              )}
              {task.status === 'paused' && (
                <Button icon={<PlayCircleOutlined aria-hidden="true" />} loading={update.isPending} onClick={() => update.mutate({ status: 'in_progress' })}>Возобновить</Button>
              )}
              <Popconfirm title="Архивировать задачу?" description="Задача останется доступна для чтения."
                okText="Архивировать" cancelText="Отмена" onConfirm={() => update.mutateAsync({ status: 'archived' }).catch(() => undefined)}>
                <Button type="text" icon={<FolderOutlined aria-hidden="true" />} disabled={update.isPending || writingReport}>В архив</Button>
              </Popconfirm>
            </div>
          )}
          {update.isError && <RequestError error={update.error} />}
        </aside>
        <div className="task-main-column">
          <section className="task-description">
            <h3>Описание</h3>
            {task.description ? <p className="task-prose">{task.description}</p> : <p className="task-muted">Описания пока нет.</p>}
            {!!task.attachments.length && <MessageAttachments attachments={task.attachments} token={token} />}
          </section>
          {showReportForm && (
            <section className="task-report">
              <h3>Итоговый отчёт</h3>
              <TaskMessageForm<TaskReport> token={token} path={`${taskPath}/report`} label="Текст отчёта" submitLabel="Завершить задачу"
                requireText onCancel={() => setWritingReport(false)} onSaved={complete} />
            </section>
          )}
          {task.status === 'completed' && (
            <section className="task-report">
              <h3>Итоговый отчёт</h3>
              {report.isPending && <Loading />}
              {report.isError && <RequestError error={report.error} retry={() => void report.refetch()} />}
              {!reportDenied && report.data && (
                <article className="task-note task-note--report">
                  <TaskPostHeader author={report.data.manager_name} userId={report.data.manager_id} createdAt={report.data.created_at} />
                  <div className="task-post-content">
                    <p className="task-prose">{report.data.text}</p>
                    {!!report.data.attachments.length && <MessageAttachments attachments={report.data.attachments} token={token} />}
                  </div>
                </article>
              )}
            </section>
          )}
          <TaskDiscussion taskId={task.id} token={token} canWrite={canWrite} />
        </div>
      </div>
      {editingAssignees && canAssign && (
        <TaskAssigneesDialog token={token} project={project} task={task} onClose={() => setEditingAssignees(false)}
          onSaved={async (saved) => {
            await onTaskChanged(saved)
            setEditingAssignees(false)
          }} />
      )}
    </>
  )
}
