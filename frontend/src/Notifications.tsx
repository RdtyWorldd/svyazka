import { BellFilled, BellOutlined, DeleteOutlined, SettingOutlined } from '@ant-design/icons'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Badge, Button, Drawer, Empty, Switch, Tooltip, message, notification } from 'antd'
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import { useNavigate } from 'react-router'
import { api, errorText } from './api'
import { timestamp } from './format'
import { Loading, RequestError } from './ui'
import { useRealtime } from './useRealtime'
import './notifications.css'

interface Notice {
  id: number
  scope: string
  title: string
  description: string | null
  path: string
  message_id: number | null
  project_id: number | null
  is_read: boolean
  created_at: string
}
interface Preferences {
  quiet: boolean
  popup: boolean
  desktop: boolean
  sound: boolean
  muted: string[]
}
interface Summary {
  counts: Record<string, number>
  messages: Record<string, number[]>
  latest: Notice[]
  mail: { id: number; subject: string; time: string; unread: boolean } | null
  settings: Preferences
}

interface State {
  data?: Summary
  error: Error | null
  token: string
  online: boolean
  saving: boolean
  save: (prefs: Preferences) => void
  read: (scope: string, through: number, messages?: number[]) => void
}
const Alerts = createContext<State | null>(null)
const summaryKey = ['notifications', 'summary']
const alertsKey = ['notifications']
const foreground = () => document.visibilityState === 'visible' && document.hasFocus()

function visible(node: Element) {
  const rect = node.getBoundingClientRect()
  const parent = node.closest('.message-log')?.getBoundingClientRect()
  return rect.width > 0 && rect.height > 0 && rect.bottom > (parent?.top ?? 0) && rect.top < (parent?.bottom ?? innerHeight)
}

function useAlerts() {
  const state = useContext(Alerts)
  if (!state) throw new Error('Нет контекста уведомлений')
  return state
}

function usePopups(data?: Summary) {
  const [popup, holder] = notification.useNotification({ placement: 'bottomRight', maxCount: 3 })
  const navigate = useNavigate()
  const audio = useRef<AudioContext | null>(null)
  const latest = useRef(data)
  const seen = useRef(new Map<string, number>())
  const lastMail = useRef('')
  const ready = useRef(false)
  const shown = useRef(new Set<string>())
  const desktop = useRef(new Map<string, Notification>())
  const timers = useRef(new Set<number>())
  useEffect(() => {
    const unlock = () => {
      if (!window.AudioContext) return
      audio.current ??= new AudioContext()
      if (audio.current.state === 'suspended') void audio.current.resume()
    }
    document.addEventListener('pointerdown', unlock)
    document.addEventListener('keydown', unlock)
    const pending = timers.current
    const active = desktop.current
    return () => {
      document.removeEventListener('pointerdown', unlock)
      document.removeEventListener('keydown', unlock)
      pending.forEach(timer => window.clearTimeout(timer))
      active.forEach(n => n.close())
      active.clear()
      void audio.current?.close()
      audio.current = null
    }
  }, [])
  useEffect(() => {
    latest.current = data
    if (!data) return
    for (const scope of new Set([...shown.current, ...desktop.current.keys()])) {
      const projectId = data.latest.find(n => n.scope === scope)?.project_id
      if (data.settings.quiet || data.settings.muted.includes(scope) ||
          (projectId && data.settings.muted.includes('project:' + projectId)) ||
          (scope === 'mail' ? !data.mail?.unread : !data.counts[scope])) {
        popup.destroy(scope)
        shown.current.delete(scope)
        desktop.current.get(scope)?.close()
        desktop.current.delete(scope)
      }
    }
    function schedule(scope: string, id: number, title: string, path: string, project?: number | null, mid?: number | null, description?: string | null) {
      if (!ready.current) return
      const timer = window.setTimeout(() => {
        timers.current.delete(timer)
        const state = latest.current
        if (!state) return
        const prefs = state.settings
        if (prefs.quiet || prefs.muted.includes(scope) || (project && prefs.muted.includes('project:' + project))) return
        if (scope === 'mail' ? (!state.mail?.unread || state.mail.id !== id) : !state.latest.some(n => n.id === id)) return
        if (foreground() && mid) {
          const row = document.querySelector('[data-room="' + scope + '"] [data-message="' + mid + '"]')
          if (row && visible(row)) return
        }
        const go = () => { navigate(path); popup.destroy(scope) }
        let desktopShown = false
        if (!foreground() && prefs.desktop && 'Notification' in window && Notification.permission === 'granted') {
          try {
            const n = new Notification(description ? title : 'Связка', { body: description || title, tag: scope, silent: true })
            desktop.current.set(scope, n)
            n.onclose = () => { if (desktop.current.get(scope) === n) desktop.current.delete(scope) }
            n.onclick = () => { window.focus(); n.close(); go() }
            desktopShown = true
          } catch { /* Some mobile browsers require a service worker. */ }
        }
        if (!desktopShown && prefs.popup) {
          shown.current.add(scope)
          popup.open({ key: scope, title, description, onClick: go, duration: 5, className: 'notice-toast',
            onClose: () => { shown.current.delete(scope) } })
        }
        const ctx = audio.current
        if (prefs.sound && ctx?.state === 'running') {
          const tone = ctx.createOscillator()
          const gain = ctx.createGain()
          tone.frequency.value = 740
          gain.gain.setValueAtTime(0.06, ctx.currentTime)
          gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.22)
          tone.connect(gain).connect(ctx.destination)
          tone.start()
          tone.stop(ctx.currentTime + 0.23)
        }
      }, 550)
      timers.current.add(timer)
    }
    for (const n of data.latest) {
      if ((seen.current.get(n.scope) ?? 0) >= n.id) continue
      seen.current.set(n.scope, n.id)
      schedule(n.scope, n.id, n.title, n.path, n.project_id, n.message_id, n.description)
    }
    if (data.mail && data.mail.time > lastMail.current) {
      lastMail.current = data.mail.time
      if (data.mail.unread) schedule('mail', data.mail.id, 'Новое письмо · ' + data.mail.subject, '/mail?id=' + data.mail.id)
    }
    ready.current = true
  }, [data, navigate, popup])
  return holder
}

export function NotificationProvider({ token, userId, children }: { token: string; userId: number; children: ReactNode }) {
  const cache = useQueryClient()
  const online = useRealtime(token, userId)
  const summary = useQuery({
    queryKey: summaryKey,
    queryFn: ({ signal }) => api<Summary>('/notifications', { token, signal }),
    retry: 2,
  })
  const popup = usePopups(summary.data)
  const settings = useMutation({
    mutationFn: (json: Preferences) => api<Preferences>('/notifications/settings', { token, json, method: 'PUT' }),
    onSuccess: prefs => cache.setQueryData<Summary>(summaryKey, prev => prev && { ...prev, settings: prefs }),
    onError: e => void message.error(errorText(e)),
  })
  const read = useCallback((scope: string, through: number, messages: number[] = []) => {
    void api('/notifications/read', { token, method: 'POST', json: { scope, through, messages } })
      .then(() => cache.invalidateQueries({ queryKey: alertsKey }))
      .catch(e => void message.error(errorText(e)))
  }, [cache, token])
  return <Alerts.Provider value={{ data: summary.data, error: summary.error, token, online, saving: settings.isPending, save: settings.mutate, read }}>
    {children}{popup}
  </Alerts.Provider>
}

export function Counter({ scope, children }: { scope: string; children?: ReactNode }) {
  const { data } = useAlerts()
  const count = data?.counts[scope] ?? 0
  return <Badge className="notice-count" count={count} size="small" color="#167c77">{children}</Badge>
}

export function Mute({ scope }: { scope: string }) {
  const { data, save, saving } = useAlerts()
  if (!data) return null
  const prefs = data.settings
  const off = prefs.muted.includes(scope)
  const label = off ? 'Включить уведомления' : 'Отключить уведомления'
  return <Tooltip title={label}><Button type="text" className="notice-mute" disabled={saving} aria-label={label}
    aria-pressed={off} onClick={() => save({ ...prefs, muted: off ? prefs.muted.filter(key => key !== scope) : [...prefs.muted, scope] })}
    icon={off ? <span className="notice-off"><BellOutlined /></span> : <BellOutlined />} /></Tooltip>
}

export function useViewed(scope?: string, log?: RefObject<HTMLDivElement | null>, content?: unknown) {
  const { data, read } = useAlerts()
  const through = data?.latest.find(n => n.scope === scope)?.id
  const pending = scope ? data?.messages[scope] : undefined
  useEffect(() => {
    if (!scope || !through || (log && !content)) return
    const box = log?.current
    let timer: number
    const check = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        if (!foreground()) return
        const ids = box ? Array.from(box.querySelectorAll<HTMLElement>('[data-message]'))
          .filter(visible).map(node => Number(node.dataset.message)).filter(id => pending?.includes(id)) : []
        if (pending?.length && !ids.length && box) return
        read(scope, through, ids)
      }, 200)
    }
    const observer = new IntersectionObserver(check, { root: box ?? null })
    box?.querySelectorAll('[data-message]').forEach(node => observer.observe(node))
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    check()
    return () => {
      window.clearTimeout(timer)
      observer.disconnect()
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [scope, through, read, log, pending, content])
}

const labels = {
  quiet: 'Не беспокоить',
  popup: 'Всплывающие уведомления',
  sound: 'Звук',
  desktop: 'Уведомления браузера',
} as const

export function NotificationCenter() {
  const { data, error, online, token, save, saving, read } = useAlerts()
  const [open, setVisible] = useState(() => sessionStorage.getItem('svyazka.notificationsOpen') === '1')
  function setOpen(value: boolean) {
    if (value) sessionStorage.setItem('svyazka.notificationsOpen', '1')
    else sessionStorage.removeItem('svyazka.notificationsOpen')
    setVisible(value)
    if (!value) configure(false)
  }
  const [settings, configure] = useState(false)
  const navigate = useNavigate()
  const cache = useQueryClient()
  const history = useInfiniteQuery({
    queryKey: ['notifications', 'history'],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) => api<Notice[]>('/notifications/history' + (pageParam ? '?before=' + pageParam : ''), { token, signal }),
    getNextPageParam: page => page.length === 50 ? page[49].id : undefined,
    enabled: open && !settings,
  })
  const update = useMutation({
    mutationFn: (id?: number) => api('/notifications/history/' + (id ?? 'read'), { token, method: id ? 'DELETE' : 'POST' }),
    onSuccess: () => cache.invalidateQueries({ queryKey: alertsKey }),
    onError: e => void message.error(errorText(e)),
  })
  const prefs = data?.settings
  async function change(key: keyof typeof labels, value: boolean) {
    if (!prefs) return
    if (key === 'desktop' && value) {
      if (!('Notification' in window) || await Notification.requestPermission() !== 'granted') {
        void message.warning('Разрешите уведомления в настройках браузера')
        return
      }
    }
    save({ ...prefs, [key]: value })
  }
  return <>
    <Tooltip title="Уведомления">
      <Button className="notice-bell" type="text" aria-label="Уведомления" onClick={() => setOpen(true)}>
        <Counter scope="system">{prefs?.quiet ? <BellFilled /> : <BellOutlined />}</Counter>
        {!online && <span className="notice-offline" aria-label="Переподключение" />}
      </Button>
    </Tooltip>
    <Drawer open={open} onClose={() => setOpen(false)} title={settings ? 'Настройки уведомлений' : 'Уведомления'}
      extra={<Button type="text" aria-label={settings ? 'К уведомлениям' : 'Настройки уведомлений'}
        icon={settings ? <BellOutlined /> : <SettingOutlined />} onClick={() => configure(!settings)} />}>
      <div className="notice-state" role="status">{online ? 'Подключено' : 'Переподключение · обновление каждые 15 секунд'}</div>
      {error && <RequestError error={error} retry={() => void cache.invalidateQueries({ queryKey: alertsKey })} />}
      {settings && prefs && <>
        {(Object.keys(labels) as Array<keyof typeof labels>).map(key => (
          <label key={key} className="notice-pref">{labels[key]}
            <Switch aria-label={labels[key]} checked={prefs[key]} disabled={saving} onChange={value => void change(key, value)} />
          </label>
        ))}
        {prefs.desktop && (!('Notification' in window) || Notification.permission !== 'granted') &&
          <p role="status">Для уведомлений на этом устройстве разрешите их в браузере.</p>}
        <p>Режим «Не беспокоить» отключает звук и всплывающие уведомления. Счётчики остаются доступны.</p>
        <p>Чтобы отключить уведомления отдельного чата, проекта, темы или задачи, нажмите на колокольчик в заголовке.</p>
        {!!prefs.muted.length && <Button disabled={saving} onClick={() => save({ ...prefs, muted: [] })}>Включить для всех ({prefs.muted.length})</Button>}
      </>}
      {settings && !prefs && !error && <Loading />}
      {!settings && <>
        <Button type="link" disabled={!data?.counts.system || update.isPending} onClick={() => update.mutate(undefined)}>Прочитать все</Button>
        {history.isPending && <Loading />}
        {history.isError && <RequestError error={history.error} retry={() => void history.refetch()} />}
        {history.data?.pages[0]?.length === 0 && <Empty description="Уведомлений пока нет" />}
        {history.data?.pages.flat().map(n => (
          <div className={'notice-item' + (n.is_read ? '' : ' unread')} key={n.id}>
            <button type="button" onClick={() => {
              if (!n.is_read) read(n.scope, n.id)
              setOpen(false)
              navigate(n.path)
            }}>
              {n.description ? <><strong>{n.title}</strong><span className="notice-description">{n.description}</span></> : n.title}
              <time>{timestamp(n.created_at).toLocaleString('ru', { dateStyle: 'short', timeStyle: 'short' })}</time>
            </button>
            <Button type="text" disabled={update.isPending} aria-label="Удалить уведомление" icon={<DeleteOutlined />} onClick={() => update.mutate(n.id)} />
          </div>
        ))}
        {history.hasNextPage && <Button loading={history.isFetchingNextPage} onClick={() => void history.fetchNextPage()}>Ещё</Button>}
      </>}
    </Drawer>
  </>
}
