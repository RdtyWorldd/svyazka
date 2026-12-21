import { NotificationProvider } from './Notifications'
import { LinkOutlined } from '@ant-design/icons'
import { QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Form, Input } from 'antd'
import { lazy, Suspense, useState } from 'react'
import { Navigate, Route, Routes, useNavigate } from 'react-router'

import { api, ApiError, type User } from './api'
import { Loading, RequestError } from './ui'

const sessionKey = 'svyazka.session'
const Workspace = lazy(() => import('./Workspace').then((module) => ({ default: module.Workspace })))

export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false } },
})

interface Credentials {
  login: string
  password: string
}

interface PasswordChange {
  current_password: string
  new_password: string
  confirm: string
}

function ChangePassword({ token, onDone, onLogout }: { token: string; onDone: () => void; onLogout: () => void }) {
  const change = useMutation({
    mutationFn: ({ current_password, new_password }: PasswordChange) =>
      api<User>('/auth/change-password', { method: 'POST', token, json: { current_password, new_password } }),
    onSuccess: onDone,
  })

  return (
    <main className="login-page">
      <section className="login-panel" aria-labelledby="password-heading">
        <div className="login-brand"><LinkOutlined aria-hidden="true" /> Связка</div>
        <h1 id="password-heading">Смените пароль</h1>
        <p className="login-note">Администратор сбросил пароль. Остальные функции станут доступны после смены пароля.</p>
        <Form<PasswordChange> layout="vertical" requiredMark={false} onFinish={(values) => change.mutate(values)}>
          <Form.Item name="current_password" label="Временный пароль" rules={[{ required: true, message: 'Введите временный пароль' }]}>
            <Input.Password autoComplete="current-password" autoFocus size="large" />
          </Form.Item>
          <Form.Item name="new_password" label="Новый пароль" rules={[{ required: true, min: 8, message: 'Не менее 8 символов' }]}>
            <Input.Password autoComplete="new-password" size="large" />
          </Form.Item>
          <Form.Item
            name="confirm"
            label="Повторите новый пароль"
            dependencies={['new_password']}
            rules={[
              { required: true, message: 'Повторите пароль' },
              ({ getFieldValue }) => ({
                validator: (_, value) => value === getFieldValue('new_password') ? Promise.resolve() : Promise.reject(new Error('Пароли не совпадают')),
              }),
            ]}
          >
            <Input.Password autoComplete="new-password" size="large" />
          </Form.Item>
          {change.isError && <RequestError error={change.error} />}
          <Button type="primary" htmlType="submit" size="large" block loading={change.isPending}>Сменить пароль</Button>
          <Button type="link" block onClick={onLogout}>Выйти</Button>
        </Form>
      </section>
    </main>
  )
}

function Login({ onLogin }: { onLogin: (token: string) => void }) {
  const login = useMutation({
    mutationFn: (json: Credentials) => api<{ access_token: string }>('/auth/login', { method: 'POST', json }),
    onSuccess: ({ access_token }) => onLogin(access_token),
  })

  return (
    <main className="login-page">
      <section className="login-panel" aria-labelledby="login-heading">
        <div className="login-brand"><LinkOutlined aria-hidden="true" /> Связка</div>
        <h1 id="login-heading">Вход в рабочее пространство</h1>
        <Form<Credentials> layout="vertical" requiredMark={false} onFinish={(values) => login.mutate(values)}>
          <Form.Item name="login" label="Логин" rules={[{ required: true, whitespace: true, message: 'Введите логин' }]}>
            <Input autoComplete="username" autoFocus size="large" />
          </Form.Item>
          <Form.Item name="password" label="Пароль" rules={[{ required: true, message: 'Введите пароль' }]}>
            <Input.Password autoComplete="current-password" size="large" />
          </Form.Item>
          {login.isError && <RequestError error={login.error} />}
          <Button type="primary" htmlType="submit" size="large" block loading={login.isPending}>Войти</Button>
        </Form>
      </section>
    </main>
  )
}

export function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(sessionKey))
  const navigate = useNavigate()
  const cache = useQueryClient()
  const profile = useQuery({
    queryKey: ['me', token],
    queryFn: ({ signal }) => api<User>('/me', { token: token ?? undefined, signal }),
    enabled: Boolean(token),
    staleTime: 30_000,
    // Регулярный запрос профиля поддерживает отметку «онлайн» и быстро показывает отозванную сессию
    refetchInterval: 60_000,
    refetchIntervalInBackground: true,
  })

  function signOut() {
    if (token) void api('/auth/logout', { method: 'POST', token }).catch(() => undefined)
    sessionStorage.removeItem(sessionKey)
    sessionStorage.removeItem('svyazka.notificationsOpen')
    setToken(null)
    cache.clear()
    navigate('/login', { replace: true })
  }

  function signIn(nextToken: string) {
    sessionStorage.setItem(sessionKey, nextToken)
    setToken(nextToken)
    navigate('/messages', { replace: true })
  }

  if (!token) {
    return (
      <Routes>
        <Route path="/login" element={<Login onLogin={signIn} />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    )
  }

  const accessDenied = profile.error instanceof ApiError && [401, 403].includes(profile.error.status)
  if (accessDenied || (!profile.data && profile.isError)) {
    return (
      <main className="login-page">
        <section className="login-panel">
          <h1>Связка</h1>
          <RequestError error={profile.error} retry={accessDenied ? undefined : () => void profile.refetch()} />
          <Button onClick={signOut}>Вернуться ко входу</Button>
        </section>
      </main>
    )
  }

  if (!profile.data) return <Loading />

  if (profile.data.must_change_password) {
    return <ChangePassword token={token} onDone={() => void profile.refetch()} onLogout={signOut} />
  }

  return (
    <NotificationProvider token={token} userId={profile.data.id}>
      <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/login" element={<Navigate to="/messages" replace />} />
          <Route path="/admin/:tab?" element={<Workspace token={token} user={profile.data} onLogout={signOut} adminSection />} />
          <Route path="/projects/:itemId/tasks/:taskId?" element={<Workspace token={token} user={profile.data} onLogout={signOut} taskSection />} />
          <Route path="/:section/:itemId?/:topicId?" element={<Workspace token={token} user={profile.data} onLogout={signOut} />} />
          <Route path="*" element={<Navigate to="/messages" replace />} />
        </Routes>
      </Suspense>
    </NotificationProvider>
  )
}
