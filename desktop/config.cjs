'use strict'
const fs = require('node:fs')

const defaults = { apiUrl: 'http://127.0.0.1:8000', centrifugoUrl: '' }

function parseUrl(value, protocols, label) {
  const url = new URL(value)
  if (!protocols.includes(url.protocol) || url.username || url.password || url.hash) {
    throw new Error(`Некорректный адрес ${label}`)
  }
  return url
}

function loadConfig(file, env = process.env) {
  if (!fs.existsSync(file)) fs.writeFileSync(file, JSON.stringify(defaults, null, 2) + '\n', { flag: 'wx' })
  const settings = { ...defaults, ...JSON.parse(fs.readFileSync(file, 'utf8')) }
  const api = parseUrl(env.SVYAZKA_API_URL || settings.apiUrl, ['http:', 'https:'], 'API')
  if (api.pathname !== '/' || api.search) throw new Error('В адресе API укажите только протокол, сервер и порт')
  const inferred = `${api.protocol === 'https:' ? 'wss:' : 'ws:'}//${api.hostname}:8001/connection/websocket`
  const ws = parseUrl(env.SVYAZKA_CENTRIFUGO_URL || settings.centrifugoUrl || inferred, ['ws:', 'wss:'], 'Centrifugo')
  return { apiUrl: api.origin, centrifugoUrl: ws.href }
}

module.exports = { loadConfig }
