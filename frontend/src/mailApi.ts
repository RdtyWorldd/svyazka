import { useQuery } from '@tanstack/react-query'
import { api, type Attachment, type ProjectPerson, type User } from './api'
import { userName } from './format'

export const folders = {
  inbox: 'Входящие', sent: 'Отправленные', drafts: 'Черновики',
  starred: 'Избранное', archive: 'Архив', trash: 'Корзина',
}
export type Folder = keyof typeof folders
export interface MailItem {
  id: number
  thread_id: number | null
  sender: ProjectPerson
  recipients: ProjectPerson[]
  subject: string
  snippet: string
  time: string
  folder: Folder
  is_read: boolean
  is_starred: boolean
  has_attachments: boolean
}
export interface Letter extends MailItem {
  body: string
  attachments: Attachment[]
}

export function usePeople(token: string, enabled = true) {
  return useQuery({
    queryKey: ['contacts'],
    queryFn: ({ signal }) => api<User[]>('/users', { token, signal }),
    enabled,
    select: users => users.map(u => ({
      value: u.id, label: userName(u),
      title: [userName(u), u.department, u.position, u.login].filter(Boolean).join(' · '),
      search: [userName(u), u.first_name + ' ' + u.last_name, u.login, u.department].join(' '),
    })),
  })
}
