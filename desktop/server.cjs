'use strict'
const http = require('node:http')
const https = require('node:https')
const fs = require('node:fs')
const path = require('node:path')

const mime = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.svg': 'image/svg+xml',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.ico': 'image/x-icon', '.woff2': 'font/woff2',
}
const hopHeaders = ['connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailer', 'transfer-encoding', 'upgrade']
function cleanHeaders(input) {
  const headers = { ...input }
  for (const key of [...hopHeaders, ...String(headers.connection || '').toLowerCase().split(',').map(s => s.trim())]) delete headers[key]
  return headers
}
function reply(res, status, message) {
  if (res.headersSent) { res.destroy(); return }
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
  res.end(JSON.stringify({ detail: message }))
}

function proxy(req, res, api, url) {
  // Use only the configured destination; never interpret a request path as a new host.
  const requestPath = url.pathname.slice(4) || '/'
  const headers = cleanHeaders(req.headers)
  delete headers.cookie
  delete headers.origin
  delete headers.referer
  headers.host = api.host
  const transport = api.protocol === 'https:' ? https : http
  const upstream = transport.request({ protocol: api.protocol, hostname: api.hostname.replace(/^\[|\]$/g, ''), port: api.port, method: req.method, path: requestPath + url.search, headers }, response => {
    const outgoing = cleanHeaders(response.headers)
    delete outgoing['set-cookie']
    // Rewrite backend redirects to the same loopback origin rather than following them externally.
    if (outgoing.location) {
      let redirect
      try { redirect = new URL(outgoing.location, api.origin + requestPath) } catch { reply(res, 502, 'Некорректное перенаправление API'); response.resume(); return }
      if (redirect.origin !== api.origin) { reply(res, 502, 'Внешнее перенаправление API запрещено'); response.resume(); return }
      outgoing.location = '/api' + redirect.pathname + redirect.search
    }
    res.writeHead(response.statusCode || 502, outgoing)
    response.on('error', () => res.destroy())
    response.pipe(res)
  })
  upstream.setTimeout(60_000, () => upstream.destroy(new Error('timeout')))
  upstream.on('error', () => reply(res, 502, 'Не удалось связаться с сервером. Проверьте запуск backend и настройки подключения.'))
  res.on('close', () => { if (!res.writableEnded) upstream.destroy() })
  req.on('error', () => upstream.destroy())
  req.pipe(upstream)
}

async function startServer({ dist, apiUrl }) {
  const root = path.resolve(dist)
  const index = path.join(root, 'index.html')
  await fs.promises.access(index, fs.constants.R_OK)
  const api = new URL(apiUrl)
  let origin
  const server = http.createServer(async (req, res) => {
    if (req.headers.host !== new URL(origin).host || (req.headers.origin && req.headers.origin !== origin) || req.headers['sec-fetch-site'] === 'cross-site' || req.headers['sec-fetch-site'] === 'same-site') {
      return reply(res, 403, 'Запрос не из приложения')
    }
    let url
    try { url = new URL(req.url, origin) } catch { return reply(res, 400, 'Некорректный адрес') }
    if (url.origin !== origin) return reply(res, 403, 'Запрос не из приложения')
    if (url.pathname === '/api' || url.pathname.startsWith('/api/')) return proxy(req, res, api, url)
    if (req.method !== 'GET' && req.method !== 'HEAD') return reply(res, 405, 'Метод недоступен')
    let file
    try { file = path.resolve(root, '.' + decodeURIComponent(url.pathname)) } catch { return reply(res, 400, 'Некорректный адрес') }
    if (file !== root && !file.startsWith(root + path.sep)) return reply(res, 403, 'Недоступный путь')
    try {
      const stat = await fs.promises.stat(file).catch(() => null)
      if (!stat?.isFile()) {
        if (url.pathname.startsWith('/assets/') || path.extname(url.pathname)) return reply(res, 404, 'Файл не найден')
        file = index // BrowserRouter: refreshes and deep links return the SPA.
      }
      const info = await fs.promises.stat(file)
      res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream', 'Content-Length': info.size, 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store' })
      if (req.method === 'HEAD') return res.end()
      const stream = fs.createReadStream(file)
      stream.on('error', () => res.destroy())
      res.on('close', () => stream.destroy())
      stream.pipe(res)
    } catch { reply(res, 500, 'Не удалось загрузить интерфейс') }
  })
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', resolve)
  })
  origin = `http://127.0.0.1:${server.address().port}`
  return { origin, close: () => { server.closeAllConnections(); return new Promise(resolve => server.close(resolve)) } }
}
module.exports = { startServer }
