import { Counter } from './Notifications'
import { EllipsisOutlined, MessageOutlined } from '@ant-design/icons'
import { Button, Dropdown } from 'antd'
import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { NavLink } from 'react-router'

const holdDelay = 500
const moveTolerance = 8

export function ProjectTopicRow({ topicId, name, to, onArchive }: { topicId: number; name: string; to: string; onArchive?: () => void }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const hold = useRef<{ timer: number; x: number; y: number } | null>(null)
  const held = useRef(false)

  useEffect(() => () => window.clearTimeout(hold.current?.timer), [])

  function cancelHold() {
    window.clearTimeout(hold.current?.timer)
    hold.current = null
  }

  function startHold(event: PointerEvent<HTMLAnchorElement>) {
    if (!onArchive || event.button !== 0 || !event.isPrimary || event.metaKey || event.ctrlKey) return

    cancelHold()
    held.current = false
    hold.current = {
      x: event.clientX,
      y: event.clientY,
      timer: window.setTimeout(() => {
        hold.current = null
        held.current = true
        setMenuOpen(true)
      }, holdDelay),
    }
  }

  function moveHold(event: PointerEvent<HTMLAnchorElement>) {
    const start = hold.current
    if (start && Math.hypot(event.clientX - start.x, event.clientY - start.y) > moveTolerance) cancelHold()
  }

  const row = (
    <div className="project-topic-row">
      <NavLink
        className={`directory-row${onArchive ? ' project-topic-link--holdable' : ''}`}
        to={to}
        end
        draggable={onArchive ? false : undefined}
        onPointerDown={startHold}
        onPointerMove={moveHold}
        onPointerUp={cancelHold}
        onPointerCancel={cancelHold}
        onPointerLeave={cancelHold}
        onContextMenu={(event) => { if (hold.current || held.current) event.preventDefault() }}
        onClick={(event) => {
          if (onArchive) event.stopPropagation()
          if (held.current && event.detail > 0) event.preventDefault()
          else setMenuOpen(false)
          held.current = false
        }}
      >
        <span className="topic-icon" aria-hidden="true"><MessageOutlined /></span>
        <span className="row-title">{name}</span>
        <Counter scope={`discussion:${topicId}`} />
      </NavLink>
      {onArchive && (
        <Button type="text" className="project-topic-actions" icon={<EllipsisOutlined aria-hidden="true" />} aria-label={`Действия темы «${name}»`} aria-haspopup="menu" aria-expanded={menuOpen} />
      )}
    </div>
  )

  if (!onArchive) return row

  return (
    <Dropdown
      open={menuOpen}
      onOpenChange={setMenuOpen}
      trigger={['click']}
      autoFocus
      placement="bottomRight"
      menu={{
        items: [{ key: 'archive', label: 'Архивировать' }],
        onClick: () => { setMenuOpen(false); onArchive() },
      }}
    >
      {row}
    </Dropdown>
  )
}
