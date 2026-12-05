import { SearchOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Form, Input, Modal, Popconfirm, Select } from 'antd'
import { useState } from 'react'

import { api, ApiError, refreshInterval, type Project, type ProjectPerson, type ProjectRoster, type Topic, type User } from './api'
import { userName } from './format'
import { Loading, PersonAvatar, Placeholder, RequestError } from './ui'

interface DialogProps {
  token: string
  onClose: () => void
}

function memberOptions(users: User[] | undefined, excluded: number[]) {
  const excludedIds = new Set(excluded)
  return (users ?? [])
    .filter((user) => user.role !== 'admin' && !excludedIds.has(user.id))
    .map((user) => ({ value: user.id, label: `${userName(user)} · ${user.login}` }))
}

export function ChatPicker({ token, userId, onClose, onOpen }: DialogProps & { userId: number; onOpen: (id: number) => void }) {
  const [search, setSearch] = useState('')
  const people = useQuery({
    queryKey: ['contacts'],
    queryFn: ({ signal }) => api<User[]>('/users', { token, signal }),
  })
  const create = useMutation({
    mutationFn: (id: number) => api<{ id: number }>('/chats', { method: 'POST', token, json: { user_id: id } }),
    onSuccess: ({ id }) => onOpen(id),
  })
  const term = search.trim().toLocaleLowerCase('ru')
  const contacts = people.data?.filter((item) => item.id !== userId && (
    `${userName(item)} ${item.first_name} ${item.last_name} ${item.login}`.toLocaleLowerCase('ru').includes(term)
  ))

  return (
    <Modal open onCancel={onClose} title="Новый чат" footer={null} centered>
      <Input
        prefix={<SearchOutlined />}
        aria-label="Поиск сотрудника"
        placeholder="Найти сотрудника"
        allowClear
        autoFocus
        value={search}
        onChange={(event) => setSearch(event.target.value)}
      />
      <div className="contact-list">
        {people.isPending && <Loading />}
        {people.isError && <RequestError error={people.error} retry={() => void people.refetch()} />}
        {create.isError && <RequestError error={create.error} />}
        {contacts?.length === 0 && <Placeholder>{term ? 'Сотрудники не найдены' : 'Список сотрудников пуст'}</Placeholder>}
        {contacts?.map((item) => (
          <button key={item.id} type="button" className="directory-row" disabled={create.isPending} onClick={() => create.mutate(item.id)}>
            <PersonAvatar id={item.id} name={userName(item)} size={36} />
            <span className="row-copy">
              <span className="row-title">{userName(item)}</span>
              {item.department && <span className="row-detail">{item.department}</span>}
            </span>
          </button>
        ))}
      </div>
    </Modal>
  )
}

interface ProjectFields {
  name: string
  member_ids?: number[]
}

export function ProjectDialog({ token, userId, onClose, onCreated }: DialogProps & {
  userId: number
  onCreated: (project: Project) => Promise<void>
}) {
  const people = useQuery({
    queryKey: ['contacts'],
    queryFn: ({ signal }) => api<User[]>('/users', { token, signal }),
  })
  const create = useMutation({
    mutationFn: ({ name, member_ids = [] }: ProjectFields) => api<Project>('/projects', {
      token,
      method: 'POST',
      json: { name: name.trim(), member_ids },
    }),
    onSuccess: onCreated,
  })
  const options = memberOptions(people.data, [userId])

  return (
    <Modal open onCancel={() => { if (!create.isPending) onClose() }} title="Новый проект" footer={null} centered>
      <Form<ProjectFields> layout="vertical" requiredMark={false} disabled={create.isPending} onFinish={(values) => create.mutate(values)}>
        <Form.Item name="name" label="Название проекта" rules={[{ required: true, whitespace: true, message: 'Введите название' }]}>
          <Input autoFocus />
        </Form.Item>
        <Form.Item name="member_ids" label="Участники (необязательно)">
          <Select<number[]>
            mode="multiple"
            placement="topLeft"
            showSearch={{ optionFilterProp: 'label' }}
            placeholder="Выберите сотрудников"
            options={options}
            loading={people.isPending}
            disabled={people.isPending}
            allowClear
          />
        </Form.Item>
        {people.isError && <RequestError error={people.error} retry={() => void people.refetch()} />}
        {create.isError && <RequestError error={create.error} />}
        <div className="dialog-actions">
          <Button onClick={onClose}>Отмена</Button>
          <Button type="primary" htmlType="submit" loading={create.isPending}>Создать проект</Button>
        </div>
      </Form>
    </Modal>
  )
}

interface AddMemberFields { user_id: number }

export function ProjectMembersDialog({ token, project, canManage, onClose }: DialogProps & {
  project: Project
  canManage: boolean
}) {
  const [form] = Form.useForm<AddMemberFields>()
  const cache = useQueryClient()
  const queryKey = ['project-members', project.id]
  const path = `/projects/${project.id}/members`
  const roster = useQuery({
    queryKey,
    queryFn: ({ signal }) => api<ProjectRoster>(path, { token, signal }),
    refetchInterval: refreshInterval,
  })
  const people = useQuery({
    queryKey: ['contacts'],
    queryFn: ({ signal }) => api<User[]>('/users', { token, signal }),
    enabled: canManage,
  })
  const add = useMutation({
    mutationFn: (json: AddMemberFields) => api<Project>(path, { token, method: 'POST', json }),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey })
      form.resetFields()
    },
  })
  const remove = useMutation({
    mutationFn: (memberId: number) => api<Project>(`${path}/${memberId}`, { token, method: 'DELETE' }),
    onSuccess: async (_project, memberId) => {
      await cache.cancelQueries({ queryKey })
      cache.setQueryData<ProjectRoster>(queryKey, (current) => current && {
        ...current,
        members: current.members.filter(({ id }) => id !== memberId),
      })
      void cache.invalidateQueries({ queryKey })
    },
  })
  const membershipChangePending = add.isPending || remove.isPending

  const accessDenied = roster.error instanceof ApiError && [401, 403, 404].includes(roster.error.status)
  const rosterData = accessDenied ? undefined : roster.data
  const members = rosterData?.members ?? []
  const excluded = members.map(({ id }) => id)
  if (project.manager_id !== null) excluded.push(project.manager_id)
  const options = memberOptions(people.data, excluded)

  return (
    <Modal open onCancel={() => { if (!membershipChangePending) onClose() }} title={`Состав проекта «${project.name}»`} footer={null} centered>
      {roster.isPending && <Loading />}
      {roster.isError && <RequestError error={roster.error} retry={() => void roster.refetch()} />}
      {rosterData && (
        <>
          <div className="project-roster">
            <h2>Руководитель проекта</h2>
            {rosterData.manager ? <ProjectPersonRow person={rosterData.manager} /> : <p>Руководитель пока не назначен</p>}
            <h2>Участники</h2>
            {members.length ? (
              <ul>
                {members.map((person) => (
                  <li key={person.id}>
                    <div className="project-roster-entry">
                      <ProjectPersonRow person={person} />
                      {canManage && (
                        <Popconfirm
                          title={`Исключить из проекта сотрудника «${person.name}»?`}
                          description="Сотрудник потеряет доступ к проекту. Его снимут с активных задач, а подтверждения готовности по этим задачам сбросятся."
                          okText="Исключить"
                          cancelText="Отмена"
                          okButtonProps={{ danger: true }}
                          styles={{ root: { maxWidth: 'min(22rem, calc(100vw - 24px))' } }}
                          disabled={membershipChangePending}
                          onOpenChange={(open) => { if (open && remove.isError) remove.reset() }}
                          onConfirm={() => remove.mutateAsync(person.id).catch(() => undefined)}
                        >
                          <Button type="text" danger disabled={membershipChangePending} aria-label={`Исключить ${person.name}`}>
                            Исключить
                          </Button>
                        </Popconfirm>
                      )}
                    </div>
                    {canManage && remove.isError && remove.variables === person.id && <RequestError error={remove.error} />}
                  </li>
                ))}
              </ul>
            ) : <p>Участников пока нет</p>}
          </div>
          {canManage && (
            <Form<AddMemberFields> form={form} layout="vertical" requiredMark={false} disabled={membershipChangePending} onFinish={(values) => add.mutate(values)}>
              <Form.Item name="user_id" label="Добавить участника" rules={[{ required: true, message: 'Выберите сотрудника' }]}>
                <Select<number>
                  placement="topLeft"
                  showSearch={{ optionFilterProp: 'label' }}
                  placeholder="Выберите сотрудника"
                  notFoundContent="Нет доступных сотрудников"
                  options={options}
                  loading={people.isPending}
                  disabled={people.isPending}
                  allowClear
                />
              </Form.Item>
              {people.isError && <RequestError error={people.error} retry={() => void people.refetch()} />}
              {add.isError && <RequestError error={add.error} />}
              <div className="dialog-actions">
                <Button type="primary" htmlType="submit" loading={add.isPending}>Добавить</Button>
              </div>
            </Form>
          )}
        </>
      )}
    </Modal>
  )
}

function ProjectPersonRow({ person }: { person: ProjectPerson }) {
  return (
    <div className="project-person">
      <PersonAvatar id={person.id} name={person.name} size={36} />
      <span>{person.name}</span>
      {person.status === 'blocked' && <span className="project-person-status">Аккаунт заблокирован</span>}
    </div>
  )
}

interface TopicFields { name: string }

export function TopicDialog({ token, projectId, onClose, onCreated }: DialogProps & { projectId: number; onCreated: (topic: Topic) => void }) {
  const create = useMutation({
    mutationFn: ({ name }: TopicFields) => api<Topic>(`/projects/${projectId}/discussions`, {
      token,
      method: 'POST',
      json: { name: name.trim() },
    }),
    onSuccess: onCreated,
  })

  return (
    <Modal open onCancel={onClose} title="Новая тема" footer={null} centered>
      <Form<TopicFields> layout="vertical" requiredMark={false} onFinish={(values) => create.mutate(values)}>
        <Form.Item name="name" label="Название темы" rules={[{ required: true, whitespace: true, message: 'Введите название' }]}>
          <Input autoFocus />
        </Form.Item>
        {create.isError && <RequestError error={create.error} />}
        <div className="dialog-actions">
          <Button onClick={onClose}>Отмена</Button>
          <Button type="primary" htmlType="submit" loading={create.isPending}>Создать тему</Button>
        </div>
      </Form>
    </Modal>
  )
}

export function ArchiveTopicDialog({ token, topic, onClose, onArchived }: DialogProps & {
  topic: Topic
  onArchived: (topic: Topic) => Promise<void>
}) {
  const archive = useMutation({
    mutationFn: () => api<Topic>(`/discussions/${topic.id}/archive`, { token, method: 'POST' }),
    onSuccess: onArchived,
  })

  return (
    <Modal
      open
      centered
      title={`Архивировать тему «${topic.name}»?`}
      okText="Архивировать"
      cancelText="Отмена"
      confirmLoading={archive.isPending}
      onOk={() => archive.mutate()}
      onCancel={() => { if (!archive.isPending) onClose() }}
    >
      <p>Архивирование окончательное. Участники смогут читать переписку.</p>
      {archive.isError && <RequestError error={archive.error} />}
    </Modal>
  )
}
