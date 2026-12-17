import { CloseOutlined, PaperClipOutlined } from '@ant-design/icons'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Alert, Button, Form, Input, Modal, Select } from 'antd'
import { useRef, useState } from 'react'

import { api, maxAttachmentSize, refreshInterval, type Project, type Task, type TaskDetail, type User } from './api'
import { userName } from './format'
import { RequestError } from './ui'

interface AssignmentFields {
  assignee_ids: number[]
}

interface TaskFields extends AssignmentFields {
  name: string
  description?: string
}

interface TaskDialogProps {
  project: Project
  token: string
  onClose: () => void
}

function useContacts(token: string) {
  return useQuery({
    queryKey: ['contacts'],
    queryFn: ({ signal }) => api<User[]>('/users', { token, signal }),
    refetchInterval: refreshInterval,
  })
}

function executorOptions(project: Project, contacts?: User[], task?: Task) {
  const members = new Set(project.member_ids)
  const options = new Map<number, string>()
  for (const person of contacts ?? []) {
    if (members.has(person.id) && person.role === 'executor') options.set(person.id, userName(person))
  }
  for (const person of task?.assignees ?? []) {
    if (!options.has(person.user_id)) {
      options.set(person.user_id, person.blocked ? `${person.name} (заблокирован)` : person.name)
    }
  }
  return Array.from(options, ([value, label]) => ({ value, label }))
}

function TaskFilesInput({ files, onChange, disabled }: {
  files: File[]
  onChange: (files: File[]) => void
  disabled: boolean
}) {
  const picker = useRef<HTMLInputElement>(null)
  const [rejected, setRejected] = useState<string[]>([])

  return (
    <div className="task-file-input">
      <input ref={picker} type="file" multiple hidden disabled={disabled} onChange={(event) => {
        const selected = Array.from(event.currentTarget.files ?? [])
        onChange([...files, ...selected.filter(({ size }) => size <= maxAttachmentSize)])
        setRejected(selected.filter(({ size }) => size > maxAttachmentSize).map(({ name }) => name))
        event.currentTarget.value = ''
      }} />
      <Button icon={<PaperClipOutlined aria-hidden="true" />} disabled={disabled} onClick={() => picker.current?.click()}>
        Прикрепить файлы
      </Button>
      {!!files.length && (
        <ul className="composer-files">
          {files.map((file, index) => (
            <li key={`${file.name}-${index}`}>
              <span>{file.name}</span>
              <Button
                type="text"
                size="small"
                icon={<CloseOutlined aria-hidden="true" />}
                aria-label={`Убрать ${file.name}`}
                disabled={disabled}
                onClick={() => onChange(files.filter((_, position) => position !== index))}
              />
            </li>
          ))}
        </ul>
      )}
      {!!rejected.length && (
        <Alert type="error" showIcon title={`Лимит на файл — 20 МиБ. Слишком большие файлы: ${rejected.join(', ')}.`} />
      )}
    </div>
  )
}

export function CreateTaskDialog({ project, token, onClose, onCreated }: TaskDialogProps & {
  onCreated: (task: TaskDetail) => void | Promise<void>
}) {
  const [files, setFiles] = useState<File[]>([])
  const contacts = useContacts(token)
  const options = executorOptions(project, contacts.data)
  const create = useMutation({
    mutationFn: ({ name, description = '', assignee_ids }: TaskFields) => {
      const body = new FormData()
      body.set('name', name.trim())
      body.set('description', description.trim())
      for (const id of assignee_ids) body.append('assignee_ids', String(id))
      for (const file of files) body.append('files', file)
      return api<TaskDetail>(`/projects/${project.id}/tasks/with-attachments`, { token, method: 'POST', body })
    },
    onSuccess: onCreated,
  })

  return (
    <Modal open onCancel={() => { if (!create.isPending) onClose() }} title="Новая задача" footer={null} centered>
      <Form<TaskFields> layout="vertical" requiredMark={false} disabled={create.isPending} onFinish={(fields) => create.mutate(fields)}>
        <Form.Item name="name" label="Название" rules={[{ required: true, whitespace: true, message: 'Введите название' }]}>
          <Input autoFocus />
        </Form.Item>
        <Form.Item name="description" label="Описание">
          <Input.TextArea autoSize={{ minRows: 3, maxRows: 8 }} />
        </Form.Item>
        <Form.Item name="assignee_ids" label="Исполнители" rules={[{ type: 'array', required: true, message: 'Выберите хотя бы одного исполнителя' }]}>
          <Select<number[]>
            mode="multiple"
            showSearch={{ optionFilterProp: 'label' }}
            options={options}
            loading={contacts.isPending}
            disabled={!contacts.isSuccess}
            placeholder="Выберите участников проекта"
          />
        </Form.Item>
        {contacts.isSuccess && !options.length && <p className="task-muted">В проекте пока нет доступных исполнителей.</p>}
        {contacts.isError && <RequestError error={contacts.error} retry={() => void contacts.refetch()} />}
        <TaskFilesInput files={files} onChange={setFiles} disabled={create.isPending} />
        {create.isError && <RequestError error={create.error} />}
        <div className="dialog-actions">
          <Button onClick={onClose}>Отмена</Button>
          <Button type="primary" htmlType="submit" loading={create.isPending} disabled={!contacts.isSuccess || !options.length}>Создать задачу</Button>
        </div>
      </Form>
    </Modal>
  )
}

export function TaskAssigneesDialog({ project, token, task, onClose, onSaved }: TaskDialogProps & {
  task: Task
  onSaved: (task: Task) => void | Promise<void>
}) {
  const contacts = useContacts(token)
  const save = useMutation({
    mutationFn: (json: AssignmentFields) => api<Task>(`/tasks/${task.id}/assignees`, { token, method: 'PUT', json }),
    onSuccess: onSaved,
  })

  return (
    <Modal open onCancel={() => { if (!save.isPending) onClose() }} title="Исполнители задачи" footer={null} centered>
      <Form<AssignmentFields>
        layout="vertical"
        requiredMark={false}
        disabled={save.isPending}
        initialValues={{ assignee_ids: task.assignees.map(({ user_id }) => user_id) }}
        onFinish={(fields) => save.mutate(fields)}
      >
        <Form.Item name="assignee_ids" label="Исполнители" rules={[{ type: 'array', required: true, message: 'Выберите хотя бы одного исполнителя' }]}>
          <Select<number[]>
            mode="multiple"
            showSearch={{ optionFilterProp: 'label' }}
            options={executorOptions(project, contacts.data, task)}
            loading={contacts.isPending}
            disabled={!contacts.isSuccess}
          />
        </Form.Item>
        <p className="task-muted">При изменении состава подтверждения готовности сбросятся.</p>
        {contacts.isError && <RequestError error={contacts.error} retry={() => void contacts.refetch()} />}
        {save.isError && <RequestError error={save.error} />}
        <div className="dialog-actions">
          <Button onClick={onClose}>Отмена</Button>
          <Button type="primary" htmlType="submit" loading={save.isPending} disabled={!contacts.isSuccess}>Сохранить</Button>
        </div>
      </Form>
    </Modal>
  )
}

export function TaskMessageForm<T>({ token, path, label, submitLabel, requireText = false, onCancel, onSaved }: {
  token: string
  path: string
  label: string
  submitLabel: string
  requireText?: boolean
  onCancel: () => void
  onSaved: (message: T) => void | Promise<void>
}) {
  const [text, setText] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const save = useMutation({
    mutationFn: () => {
      const body = new FormData()
      body.set('text', text.trim())
      for (const file of files) body.append('files', file)
      return api<T>(path, { token, method: 'POST', body })
    },
    onSuccess: onSaved,
  })
  const canSubmit = Boolean(text.trim() || (!requireText && files.length))

  return (
    <form className="task-message-form" onSubmit={(event) => {
      event.preventDefault()
      if (canSubmit && !save.isPending) save.mutate()
    }}>
      <label className="task-message-label">
        <span>{label}</span>
        <Input.TextArea value={text} onChange={(event) => setText(event.target.value)} readOnly={save.isPending}
          autoSize={{ minRows: 3, maxRows: 8 }} required={requireText} autoFocus />
      </label>
      <TaskFilesInput files={files} onChange={setFiles} disabled={save.isPending} />
      {save.isError && <RequestError error={save.error} />}
      <div className="task-form-actions">
        <Button onClick={onCancel} disabled={save.isPending}>Отмена</Button>
        <Button type="primary" htmlType="submit" disabled={!canSubmit} loading={save.isPending}>{submitLabel}</Button>
      </div>
    </form>
  )
}
