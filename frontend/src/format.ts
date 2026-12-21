import type { User } from './api'

const clock = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })
const monthDay = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short' })
const fullDate = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', year: 'numeric' })

export function userName(user: User) {
  return `${user.last_name} ${user.first_name}`
}

export function initials(name: string) {
  return name.trim().split(/\s+/).slice(0, 2).map((part) => part.charAt(0)).join('').toUpperCase()
}

export function timestamp(value: string) {
  // Storage timestamps are in UTC, including those returned without an offset.
  return new Date(/(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : `${value}Z`)
}

export function listTime(value: string) {
  const date = timestamp(value)
  const today = new Date()
  if (date.toDateString() === today.toDateString()) return clock.format(date)
  return date.getFullYear() === today.getFullYear() ? monthDay.format(date) : fullDate.format(date)
}

export function dayLabel(date: Date) {
  const today = new Date()
  if (date.toDateString() === today.toDateString()) return 'Сегодня'
  return date.getFullYear() === today.getFullYear() ? monthDay.format(date) : fullDate.format(date)
}

export function messageTime(date: Date) {
  return clock.format(date)
}
