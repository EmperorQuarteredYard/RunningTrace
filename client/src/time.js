export const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

const pad = (value) => String(value).padStart(2, '0')

export function toLocalInput(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`
}

export function parseLocalInput(value) {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

export function formatDateCN(date) {
  return `${date.getMonth() + 1}月${pad(date.getDate())}日`
}

export function formatTimeCN(date) {
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function weekdayCN(date) {
  return WEEKDAYS[date.getDay()]
}

export function minutesOfDay(date) {
  return date.getHours() * 60 + date.getMinutes()
}

export function setMinutes(date, minutes) {
  const next = new Date(date)
  const clamped = Math.max(0, Math.min(23 * 60 + 55, minutes))
  next.setHours(Math.floor(clamped / 60), clamped % 60, 0, 0)
  return next
}

export function setDatePart(date, dateString) {
  if (!dateString) return date
  const [year, month, day] = dateString.split('-').map(Number)
  if (!year || !month || !day) return date
  const next = new Date(date)
  next.setFullYear(year, month - 1, day)
  return next
}

export function formatCountdown(totalSeconds) {
  const seconds = Math.max(0, Math.round(totalSeconds))
  return `${pad(Math.floor(seconds / 60))}:${pad(seconds % 60)}`
}
