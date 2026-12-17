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
  })

  function signOut() {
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

  return (
    <NotificationProvider token={token} userId={profile.data.id}>
      <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/login" element={<Navigate to="/messages" replace />} />
          <Route path="/projects/:itemId/tasks/:taskId?" element={<Workspace token={token} user={profile.data} onLogout={signOut} taskSection />} />
          <Route path="/:section/:itemId?/:topicId?" element={<Workspace token={token} user={profile.data} onLogout={signOut} />} />
          <Route path="*" element={<Navigate to="/messages" replace />} />
        </Routes>
      </Suspense>
    </NotificationProvider>
  )
}
