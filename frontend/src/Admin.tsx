import {
  CloudServerOutlined, PauseCircleOutlined, PlayCircleOutlined, PlusOutlined, ReloadOutlined, TeamOutlined, WifiOutlined,
} from '@ant-design/icons'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert, Badge, Button, Card, Checkbox, Descriptions, Drawer, Empty, Form, Input, Modal, Popconfirm, Segmented, Select,
  Statistic, Table, Tabs, Tag, Tooltip, message,
} from 'antd'
import type { TableColumnsType as ColumnsType } from 'antd'
import { Centrifuge } from 'centrifuge'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'

import {
  api, type AdminOverview, type AdminProject, type AdminSession, type AdminStats, type AdminUser, type AdminUserCard,
  type AuditCatalog, type AuditEntry, type AuditPage, type User,
} from './api'
import { timestamp } from './format'
import { Loading, RequestError } from './ui'
import { centrifugoUrl, issueToken } from './useRealtime'
import './admin.css'

const tabs = ['overview', 'users', 'projects', 'audit'] as const
type AdminTab = typeof tabs[number]

const roleTitles: Record<User['role'], string> = { executor: 'Исполнитель', manager: 'Менеджер', admin: 'Администратор' }
const roleOptions = (Object.keys(roleTitles) as User['role'][]).map((value) => ({ value, label: roleTitles[value] }))
const statusTitles: Record<string, string> = {
  in_progress: 'в работе', in_review: 'на проверке', paused: 'приостановлена', completed: 'завершена', archived: 'в архиве',
}
const objectTitles: Record<string, string> = {
  project: 'Проект', discussion: 'Тема', task: 'Задача', message: 'Сообщение', mail: 'Письмо', session: 'Сессия',
}

const dateTime = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit',
})
const dateOnly = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' })

function fullTime(value: string | null | undefined) {
  return value ? dateTime.format(timestamp(value)).replace(',', '') : '—'
}

function shortDate(value: string | null | undefined) {
  return value ? dateOnly.format(timestamp(value)) : '—'
}

function bytes(value: number | null) {
  if (value === null) return 'Недоступно'
  const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ']
  let size = value
  let unit = 0
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024
    unit += 1
  }
  return `${size.toLocaleString('ru-RU', { maximumFractionDigits: unit ? 1 : 0 })} ${units[unit]}`
}

function personName(user: Pick<AdminUser, 'last_name' | 'first_name' | 'middle_name'>) {
  return [user.last_name, user.first_name, user.middle_name].filter(Boolean).join(' ')
}

/** Дата из <input type="date"> как начало суток по местному времени. */
function localDay(value: string, plusDays = 0) {
  const [year, month, day] = value.split('-').map(Number)
  return new Date(year, month - 1, day + plusDays)
}

function inputDate(date: Date) {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function daysAgo(days: number) {
  const date = new Date()
  date.setDate(date.getDate() - days)
  return inputDate(date)
}

function periodQuery(from: string, to: string) {
  const params = new URLSearchParams({ start: localDay(from).toISOString(), end: localDay(to, 1).toISOString() })
  return params.toString()
}

export function AdminWorkspace({ token, user, tab }: { token: string; user: User; tab?: string }) {
  const navigate = useNavigate()
  const active: AdminTab = tabs.includes(tab as AdminTab) ? tab as AdminTab : 'overview'

  return (
    <main className="admin" aria-labelledby="admin-heading">
      <header className="admin-header">
        <h1 id="admin-heading">Администрирование</h1>
      </header>
      <Tabs
        className="admin-tabs"
        activeKey={active}
        onChange={(key) => navigate(`/admin/${key}`)}
        destroyOnHidden
        items={[
          { key: 'overview', label: 'Обзор', children: <OverviewTab token={token} /> },
          { key: 'users', label: 'Пользователи', children: <UsersTab token={token} me={user} /> },
          { key: 'projects', label: 'Проекты', children: <ProjectsTab token={token} /> },
          { key: 'audit', label: 'Журнал активности', children: <AuditTab token={token} /> },
        ]}
      />
    </main>
  )
}

// ---------------- Обзор ----------------
const presets = [
  { value: 'today', label: 'Сегодня' },
  { value: 'week', label: '7 дней' },
  { value: 'month', label: '30 дней' },
  { value: 'custom', label: 'Свой период' },
]

function OverviewTab({ token }: { token: string }) {
  const [preset, setPreset] = useState('week')
  const [custom, setCustom] = useState({ from: daysAgo(6), to: daysAgo(0) })
  const range = preset === 'today' ? { from: daysAgo(0), to: daysAgo(0) }
    : preset === 'week' ? { from: daysAgo(6), to: daysAgo(0) }
      : preset === 'month' ? { from: daysAgo(29), to: daysAgo(0) } : custom
  const validRange = Boolean(range.from && range.to && range.from <= range.to)
  const overview = useQuery({
    queryKey: ['admin', 'overview'],
    queryFn: ({ signal }) => api<AdminOverview>('/admin/overview', { token, signal }),
    refetchInterval: 30_000,
  })
  const stats = useQuery({
    queryKey: ['admin', 'stats', range.from, range.to],
    queryFn: ({ signal }) => api<AdminStats>(`/admin/stats?${periodQuery(range.from, range.to)}`, { token, signal }),
    enabled: validRange,
  })

  return (
    <div className="admin-pane">
      <section className="admin-section" aria-labelledby="admin-now">
        <div className="admin-section-head">
          <div>
            <h2 id="admin-now">Текущее состояние</h2>
            <p className="admin-hint">
              Показатели отражают состояние системы на момент обновления
              {overview.data && <> · {fullTime(overview.data.as_of)}</>}
            </p>
          </div>
          <Button icon={<ReloadOutlined />} onClick={() => void overview.refetch()} loading={overview.isFetching}>Обновить</Button>
        </div>
        {overview.isError && <RequestError error={overview.error} retry={() => void overview.refetch()} />}
        <div className="admin-cards">
          <Card><Statistic title="Всего пользователей" value={overview.data?.users_total ?? '—'} prefix={<TeamOutlined />} loading={overview.isPending} /></Card>
          <Card>
            <Statistic title="Онлайн сейчас" value={overview.data?.users_online ?? '—'} prefix={<WifiOutlined />} loading={overview.isPending} />
            {overview.data && <p className="admin-card-note">Активность за последние {overview.data.online_window_minutes} мин.</p>}
          </Card>
          <Card>
            <Statistic title="Занято в файловом хранилище" value={overview.data ? bytes(overview.data.storage_bytes) : '—'}
              prefix={<CloudServerOutlined />} loading={overview.isPending} />
          </Card>
        </div>
      </section>

      <section className="admin-section" aria-labelledby="admin-period">
        <div className="admin-section-head">
          <div>
            <h2 id="admin-period">Статистика за период</h2>
            <p className="admin-hint">Агрегированные количества без содержимого сообщений, писем, проектов и задач</p>
          </div>
        </div>
        <div className="admin-toolbar">
          <Segmented options={presets} value={preset} onChange={(value) => setPreset(String(value))} />
          {preset === 'custom' && (
            <span className="admin-dates">
              <label>с <Input type="date" value={custom.from} max={custom.to} onChange={(e) => setCustom({ ...custom, from: e.target.value })} /></label>
              <label>по <Input type="date" value={custom.to} min={custom.from} onChange={(e) => setCustom({ ...custom, to: e.target.value })} /></label>
            </span>
          )}
        </div>
        {!validRange && <Alert type="warning" showIcon title="Укажите корректный период" />}
        {stats.isError && <RequestError error={stats.error} retry={() => void stats.refetch()} />}
        {validRange && (
          <p className="admin-hint">Период: {shortDate(localDay(range.from).toISOString())} — {shortDate(localDay(range.to).toISOString())} включительно</p>
        )}
        <div className="admin-cards admin-cards--period">
          <Card>
            <Statistic title="Активные пользователи" value={stats.data?.active_users ?? '—'} loading={stats.isFetching} />
            <p className="admin-card-note">Учитывается успешный вход в систему за период</p>
          </Card>
          <Card><Statistic title="Отправлено личных сообщений" value={stats.data?.messages_sent ?? '—'} loading={stats.isFetching} /></Card>
          <Card><Statistic title="Отправлено писем" value={stats.data?.mails_sent ?? '—'} loading={stats.isFetching} /></Card>
          <Card><Statistic title="Создано проектов" value={stats.data?.projects_created ?? '—'} loading={stats.isFetching} /></Card>
          <Card><Statistic title="Создано задач" value={stats.data?.tasks_created ?? '—'} loading={stats.isFetching} /></Card>
        </div>
      </section>
    </div>
  )
}

// ---------------- Пользователи ----------------
function useAdminUsers(token: string) {
  return useQuery({
    queryKey: ['admin', 'users'],
    queryFn: ({ signal }) => api<AdminUser[]>('/admin/users', { token, signal }),
  })
}

function StatusTag({ status }: { status: User['status'] }) {
  return status === 'blocked' ? <Tag color="red">Заблокирован</Tag> : <Tag color="green">Активен</Tag>
}

function OnlineBadge({ online }: { online: boolean }) {
  return <Badge status={online ? 'success' : 'default'} text={online ? 'Онлайн' : 'Не в сети'} />
}

function UsersTab({ token, me }: { token: string; me: User }) {
  const users = useAdminUsers(token)
  const [filter, setFilter] = useState('')
  const [openId, setOpenId] = useState<number | null>(null)
  const [creating, setCreating] = useState(false)
  const needle = filter.trim().toLowerCase()
  const rows = users.data?.filter((u) => !needle || u.login.toLowerCase().includes(needle) || personName(u).toLowerCase().includes(needle))
  const columns: ColumnsType<AdminUser> = [
    {
      title: 'Логин', dataIndex: 'login', sorter: (a, b) => a.login.localeCompare(b.login),
      render: (_, u) => <Button type="link" className="admin-link" onClick={() => setOpenId(u.id)}>{u.login}</Button>,
    },
    { title: 'ФИО', render: (_, u) => personName(u) },
    {
      title: 'Роль', dataIndex: 'role', render: (role: User['role']) => roleTitles[role],
      filters: roleOptions.map(({ value, label }) => ({ value, text: label })), onFilter: (value, u) => u.role === value,
    },
    {
      title: 'Состояние', dataIndex: 'status',
      render: (_, u) => <><StatusTag status={u.status} />{u.must_change_password && <Tag color="orange">Смена пароля</Tag>}</>,
    },
    { title: 'Сейчас', dataIndex: 'online', render: (online: boolean) => <OnlineBadge online={online} /> },
    { title: 'Последний вход', dataIndex: 'last_login_at', render: (value: string | null) => value ? fullTime(value) : 'Ещё не входил' },
  ]

  return (
    <div className="admin-pane">
      <div className="admin-toolbar">
        <Input.Search allowClear placeholder="Поиск по логину или ФИО" value={filter} onChange={(e) => setFilter(e.target.value)} className="admin-search" />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>Создать учётную запись</Button>
      </div>
      {users.isError && <RequestError error={users.error} retry={() => void users.refetch()} />}
      <Table<AdminUser> rowKey="id" columns={columns} dataSource={rows} loading={users.isPending} pagination={{ pageSize: 20, hideOnSinglePage: true }} />
      {openId !== null && <UserCardDrawer token={token} userId={openId} me={me} onClose={() => setOpenId(null)} />}
      {creating && <CreateUserDialog token={token} onClose={() => setCreating(false)} onCreated={(id) => { setCreating(false); setOpenId(id) }} />}
    </div>
  )
}

interface NewUser {
  login: string
  last_name: string
  first_name: string
  middle_name?: string
  department?: string
  position?: string
  role: User['role']
  password: string
  must_change_password: boolean
}

function CreateUserDialog({ token, onClose, onCreated }: { token: string; onClose: () => void; onCreated: (id: number) => void }) {
  const cache = useQueryClient()
  const create = useMutation({
    mutationFn: (json: NewUser) => api<AdminUserCard>('/admin/users', { method: 'POST', token, json }),
    onSuccess: async (user) => {
      await cache.invalidateQueries({ queryKey: ['admin'] })
      onCreated(user.id)
    },
  })

  return (
    <Modal open onCancel={() => { if (!create.isPending) onClose() }} title="Новая учётная запись" footer={null} centered destroyOnHidden>
      <Form<NewUser> layout="vertical" requiredMark={false} initialValues={{ role: 'executor', must_change_password: true }}
        onFinish={(values) => create.mutate(values)}>
        <Form.Item name="login" label="Логин" rules={[{ required: true, whitespace: true, message: 'Введите логин' }]}><Input autoFocus /></Form.Item>
        <div className="admin-form-row">
          <Form.Item name="last_name" label="Фамилия" rules={[{ required: true, whitespace: true, message: 'Введите фамилию' }]}><Input /></Form.Item>
          <Form.Item name="first_name" label="Имя" rules={[{ required: true, whitespace: true, message: 'Введите имя' }]}><Input /></Form.Item>
        </div>
        <Form.Item name="middle_name" label="Отчество"><Input /></Form.Item>
        <div className="admin-form-row">
          <Form.Item name="department" label="Подразделение"><Input /></Form.Item>
          <Form.Item name="position" label="Должность"><Input /></Form.Item>
        </div>
        <Form.Item name="role" label="Роль"><Select options={roleOptions} /></Form.Item>
        <Form.Item name="password" label="Начальный пароль" rules={[{ required: true, min: 8, message: 'Не менее 8 символов' }]}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        <Form.Item name="must_change_password" valuePropName="checked">
          <Checkbox>Потребовать смену пароля при первом входе</Checkbox>
        </Form.Item>
        {create.isError && <RequestError error={create.error} />}
        <div className="dialog-actions">
          <Button onClick={onClose} disabled={create.isPending}>Отмена</Button>
          <Button type="primary" htmlType="submit" loading={create.isPending}>Создать</Button>
        </div>
      </Form>
    </Modal>
  )
}

function UserCardDrawer({ token, userId, me, onClose }: { token: string; userId: number; me: User; onClose: () => void }) {
  const cache = useQueryClient()
  const [notice, holder] = message.useMessage()
  const [role, setRole] = useState<User['role'] | null>(null)
  const [resetOpen, setResetOpen] = useState(false)
  const card = useQuery({
    queryKey: ['admin', 'user', userId],
    queryFn: ({ signal }) => api<AdminUserCard>(`/admin/users/${userId}`, { token, signal }),
  })
  const sessions = useQuery({
    queryKey: ['admin', 'sessions', userId],
    queryFn: ({ signal }) => api<AdminSession[]>(`/admin/users/${userId}/sessions`, { token, signal }),
  })
  const action = useMutation({
    mutationFn: ({ path, method = 'POST', json }: { path: string; method?: string; json?: object; done: string }) =>
      api<unknown>(path, { method, token, json }),
    onSuccess: async (_, { done }) => {
      notice.success(done)
      setRole(null)
      await cache.invalidateQueries({ queryKey: ['admin'] })
    },
    onError: (error) => notice.error(error.message),
  })
  const user = card.data
  const self = user?.id === me.id
  const base = `/admin/users/${userId}`

  return (
    <Drawer open onClose={onClose} title={user ? `Пользователь ${user.login}` : 'Пользователь'} size="large" destroyOnHidden>
      {holder}
      {card.isPending && <Loading />}
      {card.isError && <RequestError error={card.error} retry={() => void card.refetch()} />}
      {user && (
        <div className="admin-card">
          <Descriptions column={1} size="small" bordered items={[
            { key: 'login', label: 'Логин', children: user.login },
            { key: 'name', label: 'ФИО', children: personName(user) },
            { key: 'role', label: 'Роль', children: roleTitles[user.role] },
            {
              key: 'status', label: 'Состояние учётной записи',
              children: <><StatusTag status={user.status} />{user.must_change_password && <Tag color="orange">Требуется смена пароля</Tag>}</>,
            },
            { key: 'created', label: 'Дата регистрации', children: user.created_at ? fullTime(user.created_at) : 'Нет данных (создан до обновления)' },
            { key: 'login_at', label: 'Последний вход', children: user.last_login_at ? fullTime(user.last_login_at) : 'Ещё не входил' },
            { key: 'online', label: 'Сейчас', children: <OnlineBadge online={user.online} /> },
            { key: 'projects', label: 'Проектов', children: user.projects_count },
            { key: 'tasks', label: 'Назначенных задач', children: user.assigned_tasks_count },
          ]} />

          {self && <Alert type="info" showIcon title="Это ваша учётная запись. Роль, блокировку и сброс пароля для неё изменить нельзя." />}

          <section className="admin-card-section" aria-label="Действия">
            <h3>Роль</h3>
            <div className="admin-toolbar">
              <Select className="admin-role-select" options={roleOptions} value={role ?? user.role} disabled={self} onChange={setRole} />
              <Popconfirm
                title="Изменить роль?"
                description={user.role === 'manager' ? 'Активные проекты менеджера перейдут системному менеджеру.' : undefined}
                okText="Изменить" cancelText="Отмена" disabled={!role || role === user.role}
                onConfirm={() => action.mutate({ path: `${base}/role`, method: 'PUT', json: { role }, done: 'Роль изменена' })}
              >
                <Button disabled={self || !role || role === user.role} loading={action.isPending}>Сохранить роль</Button>
              </Popconfirm>
            </div>

            <h3>Учётная запись</h3>
            <div className="admin-toolbar">
              {user.status === 'active' ? (
                <Popconfirm
                  title="Заблокировать пользователя?"
                  description={user.role === 'manager'
                    ? 'Сессии будут завершены, активные проекты перейдут системному менеджеру.'
                    : 'Все сессии пользователя будут завершены.'}
                  okText="Заблокировать" okButtonProps={{ danger: true }} cancelText="Отмена" disabled={self}
                  onConfirm={() => action.mutate({ path: `${base}/block`, done: 'Пользователь заблокирован' })}
                >
                  <Button danger disabled={self}>Заблокировать</Button>
                </Popconfirm>
              ) : (
                <Popconfirm
                  title="Разблокировать пользователя?"
                  description="Доступ к системе восстановится. Руководство проектами нужно назначить отдельно."
                  okText="Разблокировать" cancelText="Отмена"
                  onConfirm={() => action.mutate({ path: `${base}/unblock`, done: 'Пользователь разблокирован' })}
                >
                  <Button>Разблокировать</Button>
                </Popconfirm>
              )}
              <Button disabled={self} onClick={() => setResetOpen(true)}>Сбросить пароль</Button>
            </div>
          </section>

          <section className="admin-card-section" aria-label="Активные сессии">
            <div className="admin-section-head">
              <h3>Активные сессии</h3>
              {Boolean(sessions.data?.length) && (
                <Popconfirm title="Завершить все сессии пользователя?" okText="Завершить" cancelText="Отмена"
                  onConfirm={() => action.mutate({ path: `${base}/sessions`, method: 'DELETE', done: 'Сессии завершены' })}>
                  <Button size="small" danger>Завершить все</Button>
                </Popconfirm>
              )}
            </div>
            {sessions.isError && <RequestError error={sessions.error} retry={() => void sessions.refetch()} />}
            {sessions.data?.length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Активных сессий нет" />}
            <ul className="admin-sessions">
              {sessions.data?.map((s) => (
                <li key={s.id}>
                  <div>
                    <div className="admin-session-title">Сессия №{s.id} <OnlineBadge online={s.online} /></div>
                    <div className="admin-hint">Вход: {fullTime(s.created_at)} · активность: {fullTime(s.last_seen_at)}</div>
                    <div className="admin-hint">{[s.ip, s.user_agent].filter(Boolean).join(' · ') || 'Устройство не указано'}</div>
                  </div>
                  <Popconfirm title="Завершить сессию?" description="Запросы из этой сессии будут отклоняться." okText="Завершить" cancelText="Отмена"
                    onConfirm={() => action.mutate({ path: `${base}/sessions/${s.id}`, method: 'DELETE', done: 'Сессия завершена' })}>
                    <Button size="small">Завершить</Button>
                  </Popconfirm>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
      {resetOpen && user && (
        <ResetPasswordDialog token={token} user={user} onClose={() => setResetOpen(false)} onDone={() => {
          setResetOpen(false)
          notice.success('Пароль сброшен. Пользователь сменит его при следующем входе')
          void cache.invalidateQueries({ queryKey: ['admin'] })
        }} />
      )}
    </Drawer>
  )
}

function ResetPasswordDialog({ token, user, onClose, onDone }: { token: string; user: AdminUser; onClose: () => void; onDone: () => void }) {
  const reset = useMutation({
    mutationFn: (temporary_password: string) =>
      api<AdminUserCard>(`/admin/users/${user.id}/reset-password`, { method: 'POST', token, json: { temporary_password } }),
    onSuccess: onDone,
  })

  return (
    <Modal open onCancel={() => { if (!reset.isPending) onClose() }} title={`Сброс пароля: ${user.login}`} footer={null} centered destroyOnHidden>
      <p className="admin-hint">Все сессии пользователя будут завершены. При следующем входе он обязан сменить временный пароль.</p>
      <Form<{ temporary_password: string }> layout="vertical" requiredMark={false} onFinish={({ temporary_password }) => reset.mutate(temporary_password)}>
        <Form.Item name="temporary_password" label="Временный пароль" rules={[{ required: true, min: 8, message: 'Не менее 8 символов' }]}>
          <Input.Password autoComplete="new-password" autoFocus />
        </Form.Item>
        {reset.isError && <RequestError error={reset.error} />}
        <div className="dialog-actions">
          <Button onClick={onClose} disabled={reset.isPending}>Отмена</Button>
          <Button type="primary" danger htmlType="submit" loading={reset.isPending}>Сбросить пароль</Button>
        </div>
      </Form>
    </Modal>
  )
}

// ---------------- Проекты ----------------
function ProjectsTab({ token }: { token: string }) {
  const projects = useQuery({
    queryKey: ['admin', 'projects'],
    queryFn: ({ signal }) => api<AdminProject[]>('/admin/projects', { token, signal }),
  })
  const [editing, setEditing] = useState<AdminProject | null>(null)
  const columns: ColumnsType<AdminProject> = [
    { title: '№', dataIndex: 'id', width: 70 },
    { title: 'Название', dataIndex: 'name' },
    {
      title: 'Состояние', dataIndex: 'status',
      render: (status: AdminProject['status']) => status === 'archived' ? <Tag>Архив</Tag> : <Tag color="green">Активен</Tag>,
    },
    {
      title: 'Руководитель',
      render: (_, p) => p.manager
        ? <span>{p.manager.login} <span className="admin-hint">({p.manager.name})</span>{p.manager.status === 'blocked' && <Tag color="red">Заблокирован</Tag>}</span>
        : <Tag color="orange">Системный менеджер</Tag>,
    },
    { title: 'Участников', render: (_, p) => p.members.length },
    { title: 'Создан', dataIndex: 'created_at', render: shortDate },
    { title: 'Изменён', dataIndex: 'updated_at', render: (value: string | null) => fullTime(value) },
    {
      title: '', key: 'actions',
      render: (_, p) => <Button size="small" onClick={() => setEditing(p)}>{p.manager ? 'Заменить руководителя' : 'Назначить руководителя'}</Button>,
    },
  ]

  return (
    <div className="admin-pane">
      <p className="admin-hint">
        Доступны только организационные данные. Состав участников меняет руководитель проекта; обсуждения, задачи,
        замечания, комментарии и вложения через этот раздел недоступны.
      </p>
      {projects.isError && <RequestError error={projects.error} retry={() => void projects.refetch()} />}
      <Table<AdminProject>
        rowKey="id" columns={columns} dataSource={projects.data} loading={projects.isPending}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        expandable={{
          expandedRowRender: (p) => p.members.length ? (
            <ul className="admin-members">
              {p.members.map((u) => (
                <li key={u.id}>{u.login} <span className="admin-hint">· {u.name} · {roleTitles[u.role]}</span>{u.status === 'blocked' && <Tag color="red">Заблокирован</Tag>}</li>
              ))}
            </ul>
          ) : <span className="admin-hint">Участников нет</span>,
        }}
      />
      {editing && <ManagerDialog token={token} project={editing} onClose={() => setEditing(null)} />}
    </div>
  )
}

function ManagerDialog({ token, project, onClose }: { token: string; project: AdminProject; onClose: () => void }) {
  const cache = useQueryClient()
  const users = useAdminUsers(token)
  const [managerId, setManagerId] = useState<number>()
  const candidates = users.data?.filter((u) => u.role === 'manager' && u.status === 'active' && u.id !== project.manager?.id)
  const assign = useMutation({
    mutationFn: (manager_id: number) => api<AdminProject>(`/admin/projects/${project.id}/manager`, { method: 'PUT', token, json: { manager_id } }),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ['admin'] })
      onClose()
    },
  })

  return (
    <Modal open onCancel={() => { if (!assign.isPending) onClose() }} title={`Руководитель проекта №${project.id}`} footer={null} centered destroyOnHidden>
      <p className="admin-hint">
        Текущий: {project.manager ? `${project.manager.login} (${project.manager.name})` : 'системный менеджер'}.
        Выбрать можно только активного пользователя с ролью менеджера.
      </p>
      {users.isError && <RequestError error={users.error} />}
      <Select<number>
        className="admin-wide" showSearch optionFilterProp="label" placeholder="Выберите менеджера" loading={users.isPending}
        value={managerId} onChange={setManagerId}
        options={candidates?.map((u) => ({ value: u.id, label: `${u.login} · ${personName(u)}` }))}
        notFoundContent="Нет активных менеджеров"
      />
      {assign.isError && <RequestError error={assign.error} />}
      <div className="dialog-actions">
        <Button onClick={onClose} disabled={assign.isPending}>Отмена</Button>
        <Button type="primary" disabled={!managerId} loading={assign.isPending} onClick={() => managerId && assign.mutate(managerId)}>Назначить</Button>
      </div>
    </Modal>
  )
}

// ---------------- Журнал активности ----------------
function userRef(ref: AuditEntry['actor'], fallback: string) {
  return ref?.login ?? fallback
}

function actionText(entry: AuditEntry) {
  if (entry.action === 'task.status_changed' && entry.detail) return `${entry.label}: ${statusTitles[entry.detail] ?? entry.detail}`
  if ((entry.action === 'admin.role_changed' || entry.action === 'admin.user_created') && entry.detail) {
    return `${entry.label}: ${roleTitles[entry.detail as User['role']] ?? entry.detail}`
  }
  return entry.label
}

function subjectText(entry: AuditEntry) {
  const parts: string[] = []
  if (entry.target?.login) parts.push(entry.target.login)
  if (entry.action === 'project.manager_replaced' && entry.detail === 'system') parts.push('системный менеджер')
  if (entry.object) {
    const title = entry.object.type.endsWith('_attachment') ? 'Вложение' : objectTitles[entry.object.type] ?? entry.object.type
    if (!(entry.object.type === 'project' && entry.object.id === entry.project_id)) parts.push(`${title} №${entry.object.id}`)
  }
  if (entry.project_id !== null) parts.push(parts.length ? `проект №${entry.project_id}` : `Проект №${entry.project_id}`)
  return parts.join(', ') || '—'
}

const auditColumns: ColumnsType<AuditEntry> = [
  { title: 'Дата и время', dataIndex: 'created_at', width: 180, render: (value: string) => fullTime(value) },
  {
    title: 'Инициатор', width: 160,
    render: (_, e) => userRef(e.actor, e.action === 'auth.login_failed' ? 'неизвестный логин' : 'система'),
  },
  { title: 'Действие', render: (_, e) => <><Tag>{e.category_label}</Tag>{actionText(e)}</> },
  { title: 'Получатель или объект', render: (_, e) => subjectText(e) },
]

function AuditTable({ items, loading }: { items: AuditEntry[]; loading?: boolean }) {
  return (
    <Table<AuditEntry> rowKey="id" size="small" columns={auditColumns} dataSource={items} loading={loading}
      pagination={false} locale={{ emptyText: 'Событий нет' }} />
  )
}

function AuditTab({ token }: { token: string }) {
  const [mode, setMode] = useState<'feed' | 'history'>('feed')
  return (
    <div className="admin-pane">
      <div className="admin-toolbar">
        <Segmented
          options={[{ value: 'feed', label: 'Лента событий' }, { value: 'history', label: 'История событий' }]}
          value={mode} onChange={(value) => setMode(value as 'feed' | 'history')}
        />
        <span className="admin-hint">Журнал не содержит текстов сообщений и писем, названий задач и тем, имён файлов и паролей</span>
      </div>
      {mode === 'feed' ? <AuditFeed token={token} /> : <AuditHistory token={token} />}
    </div>
  )
}

const FEED_LIMIT = 500

function AuditFeed({ token }: { token: string }) {
  const [shown, setShown] = useState<AuditEntry[]>([])
  const [pending, setPending] = useState<AuditEntry[]>([])
  const [paused, setPaused] = useState(false)
  const [live, setLive] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const pausedRef = useRef(false)
  const known = useRef(new Set<number>())
  const maxId = useRef(0)
  const syncing = useRef<Promise<void> | null>(null)

  const accept = useCallback((entries: AuditEntry[]) => {
    const fresh = entries.filter((e) => !known.current.has(e.id))
    if (!fresh.length) return
    fresh.forEach((e) => {
      known.current.add(e.id)
      maxId.current = Math.max(maxId.current, e.id)
    })
    const merge = (list: AuditEntry[]) => [...fresh, ...list].sort((a, b) => b.id - a.id)
    if (pausedRef.current) setPending((list) => merge(list))
    else setShown((list) => merge(list).slice(0, FEED_LIMIT))
  }, [])

  // Догрузка по REST: всё, что появилось после последней известной записи (переподключение, пауза, сбой realtime)
  const catchUp = useCallback(() => {
    syncing.current ??= (async () => {
      try {
        let more = true
        while (more) {
          const page = await api<AuditPage>(`/admin/audit?after_id=${maxId.current}&limit=200`, { token })
          accept(page.items)
          more = page.has_more && page.items.length > 0
        }
        setError(null)
      } catch (e) {
        setError(e)
      } finally {
        syncing.current = null
      }
    })()
    return syncing.current
  }, [accept, token])

  useEffect(() => {
    let disposed = false
    void (async () => {
      try {
        const page = await api<AuditPage>('/admin/audit?limit=100', { token })
        if (!disposed) accept(page.items)
      } catch (e) {
        if (!disposed) setError(e)
      } finally {
        if (!disposed) setLoading(false)
      }
    })()
    const client = new Centrifuge(centrifugoUrl(), { getToken: () => issueToken('/realtime/token', token) })
    const sub = client.newSubscription('admin:audit', { getToken: () => issueToken('/admin/audit/token', token) })
    sub.on('publication', (ctx) => { if (ctx.data?.entry) accept([ctx.data.entry as AuditEntry]) })
    sub.on('subscribed', () => { if (!disposed) { setLive(true); void catchUp() } })
    const offline = () => { if (!disposed) setLive(false) }
    sub.on('subscribing', offline)
    sub.on('unsubscribed', offline)
    client.on('disconnected', offline)
    sub.subscribe()
    client.connect()
    return () => {
      disposed = true
      client.disconnect()
    }
  }, [accept, catchUp, token])

  // Без realtime лента опрашивает сервер; во время паузы новые записи копятся в буфере
  useEffect(() => {
    if (live) return
    const timer = window.setInterval(() => void catchUp(), 5000)
    return () => window.clearInterval(timer)
  }, [live, catchUp])

  function pause() {
    pausedRef.current = true
    setPaused(true)
  }

  async function resume() {
    pausedRef.current = false
    setPaused(false)
    setShown((list) => [...pending, ...list].sort((a, b) => b.id - a.id).slice(0, FEED_LIMIT))
    setPending([])
    await catchUp()
  }

  return (
    <>
      <div className="admin-toolbar">
        {paused ? (
          <Button type="primary" icon={<PlayCircleOutlined />} onClick={() => void resume()}>
            Продолжить{pending.length ? ` · новых: ${pending.length}` : ''}
          </Button>
        ) : (
          <Button icon={<PauseCircleOutlined />} onClick={pause}>Пауза</Button>
        )}
        <Tooltip title={live ? 'Новые события приходят сразу' : 'Нет подписки на обновления: лента опрашивает сервер каждые 5 секунд'}>
          <Badge status={live ? 'success' : 'warning'} text={live ? 'В реальном времени' : 'Опрос сервера'} />
        </Tooltip>
        {paused && <span className="admin-hint">Отображение приостановлено. Сервер продолжает вести журнал, события сохраняются.</span>}
      </div>
      {Boolean(error) && <RequestError error={error} retry={() => void catchUp()} />}
      <AuditTable items={shown} loading={loading} />
      {shown.length >= FEED_LIMIT && <p className="admin-hint">Показаны последние {FEED_LIMIT} событий. Полный журнал — в истории событий.</p>}
    </>
  )
}

interface HistoryFilters {
  from: string
  to: string
  userId?: number
  type?: string
}

function AuditHistory({ token }: { token: string }) {
  const [draft, setDraft] = useState<HistoryFilters>({ from: daysAgo(6), to: daysAgo(0) })
  const [filters, setFilters] = useState<HistoryFilters>(draft)
  const users = useAdminUsers(token)
  const catalog = useQuery({
    queryKey: ['admin', 'audit-actions'],
    queryFn: ({ signal }) => api<AuditCatalog>('/admin/audit/actions', { token, signal }),
    staleTime: Infinity,
  })
  const typeOptions = useMemo(() => {
    const data = catalog.data
    if (!data) return undefined
    return Object.entries(data.categories).map(([category, label]) => ({
      label,
      options: [
        { value: `category:${category}`, label: `${label}: все события` },
        ...data.actions.filter((a) => a.category === category).map((a) => ({ value: `action:${a.action}`, label: a.label })),
      ],
    }))
  }, [catalog.data])
  const valid = Boolean(filters.from && filters.to && filters.from <= filters.to)
  const history = useInfiniteQuery({
    queryKey: ['admin', 'audit', filters],
    enabled: valid,
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams(periodQuery(filters.from, filters.to))
      params.set('limit', '100')
      if (filters.userId) params.set('user_id', String(filters.userId))
      if (filters.type) {
        const [kind, value] = filters.type.split(':')
        params.set(kind === 'category' ? 'category' : 'action', value)
      }
      if (pageParam) params.set('before_id', String(pageParam))
      return api<AuditPage>(`/admin/audit?${params}`, { token, signal })
    },
    getNextPageParam: (last) => last.has_more ? last.items[last.items.length - 1]?.id : undefined,
  })
  const items = history.data?.pages.flatMap((page) => page.items) ?? []

  return (
    <>
      <div className="admin-toolbar admin-filters">
        <span className="admin-dates">
          <label>с <Input type="date" value={draft.from} max={draft.to} onChange={(e) => setDraft({ ...draft, from: e.target.value })} /></label>
          <label>по <Input type="date" value={draft.to} min={draft.from} onChange={(e) => setDraft({ ...draft, to: e.target.value })} /></label>
        </span>
        <Select<number>
          allowClear showSearch optionFilterProp="label" placeholder="Пользователь (инициатор или получатель)" className="admin-filter"
          value={draft.userId} onChange={(userId) => setDraft({ ...draft, userId })} loading={users.isPending}
          options={users.data?.map((u) => ({ value: u.id, label: `${u.login} · ${personName(u)}` }))}
        />
        <Select<string>
          allowClear showSearch optionFilterProp="label" placeholder="Тип события" className="admin-filter"
          value={draft.type} onChange={(type) => setDraft({ ...draft, type })} loading={catalog.isPending}
          options={typeOptions}
        />
        <Button type="primary" onClick={() => setFilters(draft)}>Применить</Button>
        <Button onClick={() => {
          const reset = { from: daysAgo(6), to: daysAgo(0) }
          setDraft(reset)
          setFilters(reset)
        }}>Сбросить</Button>
      </div>
      {!valid && <Alert type="warning" showIcon title="Укажите корректный период" />}
      {history.isError && <RequestError error={history.error} retry={() => void history.refetch()} />}
      <AuditTable items={items} loading={history.isPending && valid} />
      {history.hasNextPage && (
        <div className="admin-more">
          <Button onClick={() => void history.fetchNextPage()} loading={history.isFetchingNextPage}>Показать ещё</Button>
        </div>
      )}
    </>
  )
}
