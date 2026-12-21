export interface User {
  id: number
  login: string
  first_name: string
  last_name: string
  role: 'executor' | 'manager' | 'admin'
  status: 'active' | 'blocked'
  department: string | null
  position: string | null
  must_change_password?: boolean
}

export interface AdminUser extends User {
  middle_name: string | null
  created_at: string | null
  last_login_at: string | null
  blocked_at: string | null
  online: boolean
  must_change_password: boolean
}

export interface AdminUserCard extends AdminUser {
  projects_count: number
  assigned_tasks_count: number
}

export interface AdminSession {
  id: number
  created_at: string
  last_seen_at: string
  expires_at: string
  user_agent: string | null
  ip: string | null
  online: boolean
}

export interface AdminOverview {
  as_of: string
  users_total: number
  users_online: number
  storage_bytes: number | null
  online_window_minutes: number
}

export interface AdminStats {
  start: string
  end: string
  active_users: number
  active_users_rule: string
  messages_sent: number
  mails_sent: number
  projects_created: number
  tasks_created: number
}

export interface AdminPerson {
  id: number
  login: string
  name: string
  role: User['role']
  status: User['status']
}

export interface AdminProject {
  id: number
  name: string
  status: 'active' | 'archived'
  manager: AdminPerson | null
  system_manager: boolean
  members: AdminPerson[]
  created_at: string | null
  updated_at: string | null
}

export interface AuditEntry {
  id: number
  created_at: string
  action: string
  category: string
  category_label: string
  label: string
  actor: { id: number | null; login: string | null } | null
  target: { id: number | null; login: string | null } | null
  object: { type: string; id: number } | null
  project_id: number | null
  detail: string | null
}

export interface AuditPage {
  items: AuditEntry[]
  has_more: boolean
}

export interface AuditCatalog {
  categories: Record<string, string>
  actions: { action: string; category: string; category_label: string; label: string }[]
}

export interface Chat {
  id: number
  peer: { id: number; name: string; status: User['status'] }
  last_message: {
    id: number
    sender_id: number
    text: string
    created_at: string
    has_attachments: boolean
  } | null
}

export interface Project {
  id: number
  name: string
  status: 'active' | 'archived'
  manager_id: number | null
  member_ids: number[]
}

export interface ProjectPerson {
  id: number
  name: string
  status: User['status']
}

export interface ProjectRoster {
  manager: ProjectPerson | null
  members: ProjectPerson[]
}

export interface Topic {
  id: number
  project_id: number
  name: string
  status: Project['status']
}

export interface Attachment {
  id: number
  type: 'photo' | 'video' | 'audio' | 'document'
  file_name: string
  url: string
  download_url?: string
}

export interface Message {
  id: number
  sender_id: number
  sender_name?: string
  text: string
  created_at: string
  attachments: Attachment[]
}

export type TaskStatus = 'in_progress' | 'in_review' | 'paused' | 'completed' | 'archived'

export interface TaskAssignee {
  user_id: number
  name: string
  ready: boolean
  blocked: boolean
}

export interface Task {
  id: number
  project_id: number
  name: string
  description: string
  status: TaskStatus
  assignees: TaskAssignee[]
}

export interface TaskDetail extends Task {
  attachments: Attachment[]
}

export interface TaskNote extends Message {
  task_id: number
  comments: TaskComment[]
}

export interface TaskComment extends Message {
  note_id: number
}

export interface TaskReport {
  id: number
  task_id: number
  manager_id: number
  manager_name: string
  text: string
  created_at: string
  attachments: Attachment[]
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

type ApiOptions = RequestInit & { token?: string; json?: object }

async function request(path: string, { token, json, ...options }: ApiOptions = {}) {
  const headers = new Headers(options.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (json) headers.set('Content-Type', 'application/json')

  const response = await fetch(`/api${path}`, {
    ...options,
    headers,
    body: json ? JSON.stringify(json) : options.body,
  })

  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const message = typeof body?.detail === 'string'
      ? body.detail
      : 'Сервер не смог обработать запрос. Попробуйте ещё раз.'
    if (path.startsWith('/mail/') && response.status === 404 && message === 'Not Found') {
      throw new ApiError('Сервер не поддерживает этот запрос почты. Проверьте версию backend.', 404)
    }
    throw new ApiError(message, response.status)
  }

  return response
}

export async function api<T>(path: string, options?: ApiOptions): Promise<T> {
  const response = await request(path, options)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export async function attachmentBlob(path: string, token: string, signal?: AbortSignal) {
  const response = await request(path, { token, signal })
  return response.blob()
}

export function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'Не удалось связаться с сервером.'
}

export const maxAttachmentSize = 20 * 1024 * 1024
