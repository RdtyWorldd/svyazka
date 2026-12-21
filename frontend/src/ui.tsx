import { Alert, Avatar, Button, Spin } from 'antd'
import type { ReactNode } from 'react'

import { errorText } from './api'
import { initials } from './format'

const avatarColors = ['#dcebf7', '#dcefea', '#f1e7f2', '#f5eadc', '#e4e6f4']

export function PersonAvatar({ id, name, size = 40 }: { id: number; name: string; size?: number }) {
  return <Avatar size={size} style={{ backgroundColor: avatarColors[id % avatarColors.length] }} className="person-avatar">{initials(name)}</Avatar>
}

export function Placeholder({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="placeholder">
      {icon && <div className="placeholder-icon" aria-hidden="true">{icon}</div>}
      <div>{children}</div>
    </div>
  )
}

export function Loading() {
  return <div className="loading" role="status" aria-label="Загрузка"><Spin /></div>
}

export function RequestError({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <Alert
      className="request-error"
      type="error"
      showIcon
      title={errorText(error)}
      action={retry && <Button size="small" onClick={retry}>Повторить</Button>}
    />
  )
}
