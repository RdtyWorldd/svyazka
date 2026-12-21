import { useQueryClient } from '@tanstack/react-query'
import { Centrifuge, UnauthorizedError } from 'centrifuge'
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router'
import { api, ApiError } from './api'

function activeChannel(path: string) {
  const chat = path.match(/^\/messages\/(\d+)$/)
  if (chat) return 'chat:' + chat[1]
  const topic = path.match(/^\/projects\/\d+\/(\d+)$/)
  if (topic) return 'discussion:' + topic[1]
  const task = path.match(/^\/projects\/\d+\/tasks\/(\d+)$/)
  if (task) return 'task:' + task[1]
}

const projectKeys = ['projects', 'topics', 'project-members', 'project-tasks', 'task', 'task-notes', 'task-report']
const activityKeys = [...projectKeys, 'history', 'attachments']
const allKeys = [...activityKeys, 'chats', 'mail', 'contacts', 'me']
const rooms = { chat: 'chats', discussion: 'discussions', task: 'tasks' }

export async function issueToken(path: string, token: string) {
  try {
    const auth = await api<{ token: string; enabled?: boolean }>(path, { token })
    if (auth.enabled === false) throw new UnauthorizedError('Centrifugo отключён')
    return auth.token
  } catch (e) {
    if (e instanceof ApiError && [401, 403, 404].includes(e.status)) throw new UnauthorizedError(e.message)
    throw e
  }
}

declare global {
  interface Window {
    svyazkaDesktop?: { readonly centrifugoUrl: string }
  }
}

export function centrifugoUrl() {
  return window.svyazkaDesktop?.centrifugoUrl || import.meta.env.VITE_CENTRIFUGO_URL ||
    (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.hostname + ':8001/connection/websocket'
}

export function useRealtime(token: string, userId: number) {
  const cache = useQueryClient()
  const room = activeChannel(useLocation().pathname)
  const [connection, setConnection] = useState<{ client: Centrifuge; sync: (event: string) => void }>()
  const [online, setOnline] = useState(false)

  useEffect(() => {
    let disposed = false
    let timer: number | undefined
    const keys = new Set<string>()
    function sync(event = 'sync') {
      if (disposed) return
      keys.add('notifications')
      const affected = {
        counters: [], mail: ['mail'], contacts: ['contacts'], chats: ['chats'],
        chat: ['chats', 'history', 'attachments'], activity: activityKeys,
      }[event] ?? allKeys
      affected.forEach(key => keys.add(key))
      if (timer !== undefined) return
      timer = window.setTimeout(() => {
        timer = undefined
        const batch = new Set(keys)
        keys.clear()
        void cache.invalidateQueries({ predicate: q => batch.has(String(q.queryKey[0])) })
      }, 70)
    }
    const socket = new Centrifuge(centrifugoUrl(), { getToken: () => issueToken('/realtime/token', token) })
    const personal = socket.newSubscription('user:' + userId, {
      getToken: () => issueToken('/notifications/token', token),
    })
    personal.on('publication', ctx => sync(ctx.data.event))
    personal.on('subscribed', () => {
      if (!disposed) { setOnline(true); sync() }
    })
    const offline = () => { if (!disposed) setOnline(false) }
    personal.on('subscribing', offline)
    personal.on('unsubscribed', offline)
    socket.on('connecting', offline)
    socket.on('disconnected', offline)
    personal.subscribe()
    socket.connect()
    setConnection({ client: socket, sync })
    return () => {
      disposed = true
      window.clearTimeout(timer)
      socket.disconnect()
    }
  }, [token, userId, cache])

  useEffect(() => {
    if (!connection || !room) return
    const { client, sync } = connection
    const [kind, id] = room.split(':')
    const endpoint = rooms[kind as keyof typeof rooms]
    const sub = client.newSubscription(room, {
      getToken: () => issueToken('/' + endpoint + '/' + id + '/token', token),
    })
    sub.on('publication', () => sync(kind === 'chat' ? 'chat' : 'activity'))
    sub.subscribe()
    return () => { client.removeSubscription(sub) }
  }, [connection, room, token])

  useEffect(() => {
    if (online) return
    const timer = window.setInterval(() => {
      void cache.invalidateQueries({ predicate: q => ['notifications', ...allKeys].includes(String(q.queryKey[0])) })
    }, 15000)
    return () => window.clearInterval(timer)
  }, [online, cache])
  return online
}
