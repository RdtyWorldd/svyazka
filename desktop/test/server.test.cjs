'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const os = require('node:os')
const path = require('node:path')
const http = require('node:http')
const { startServer } = require('../server.cjs')
const { loadConfig } = require('../config.cjs')

async function fixture(t) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'svyazka-desktop-'))
  await fs.writeFile(path.join(dir, 'index.html'), '<html>Связка</html>')
  await fs.mkdir(path.join(dir, 'assets'))
  await fs.writeFile(path.join(dir, 'assets', 'main.js'), 'console.log("ok")')
  const backend = http.createServer(async (req, res) => {
    if (req.url === '/redirect') { res.writeHead(307, { location: '/file' }); return res.end() }
    if (req.url === '/external') { res.writeHead(302, { location: 'https://example.com' }); return res.end() }
    if (req.url === '/file') { res.writeHead(200, { 'Content-Type': 'application/octet-stream' }); return res.end(Buffer.from([0, 1, 255])) }
    const data = []
    for await (const chunk of req) data.push(chunk)
    res.setHeader('content-type', 'application/json')
    res.end(JSON.stringify({ url: req.url, method: req.method, authorization: req.headers.authorization, contentType: req.headers['content-type'], body: Buffer.concat(data).toString() }))
  })
  await new Promise(resolve => backend.listen(0, '127.0.0.1', resolve))
  const apiUrl = `http://127.0.0.1:${backend.address().port}`
  const local = await startServer({ dist: dir, apiUrl })
  t.after(async () => { await local.close(); backend.closeAllConnections(); await new Promise(resolve => backend.close(resolve)); await fs.rm(dir, { recursive: true, force: true }) })
  return { ...local, dir, apiUrl }
}

test('loads the existing SPA, including deep links and JS assets', async t => {
  const { origin } = await fixture(t)
  for (const route of ['/', '/messages/42', '/projects/1/tasks/3', '/admin']) {
    const response = await fetch(origin + route)
    assert.equal(response.status, 200)
    assert.match(await response.text(), /Связка/)
  }
  const js = await fetch(origin + '/assets/main.js')
  assert.match(js.headers.get('content-type'), /javascript/)
  assert.equal(await js.text(), 'console.log("ok")')
  assert.equal((await fetch(origin + '/assets/missing.js')).status, 404)
})

test('proxies JSON, bearer token, query parameters, and binary downloads', async t => {
  const { origin } = await fixture(t)
  const r = await fetch(origin + '/api/auth/login?lang=ru', { method: 'POST', headers: { authorization: 'Bearer test', 'content-type': 'application/json' }, body: '{"login":"example"}' })
  assert.deepEqual(await r.json(), { url: '/auth/login?lang=ru', method: 'POST', authorization: 'Bearer test', contentType: 'application/json', body: '{"login":"example"}' })
  const download = await fetch(origin + '/api/file')
  assert.deepEqual(new Uint8Array(await download.arrayBuffer()), Uint8Array.of(0, 1, 255))
  const form = new FormData()
  form.set('file', new Blob(['attachment']), 'test.txt')
  const upload = await fetch(origin + '/api/upload', { method: 'POST', body: form })
  const uploaded = await upload.json()
  assert.match(uploaded.contentType, /multipart\/form-data; boundary=/)
  assert.match(uploaded.body, /attachment/)
})

test('keeps redirects local and rejects cross-origin requests', async t => {
  const { origin } = await fixture(t)
  const redirect = await fetch(origin + '/api/redirect', { redirect: 'manual' })
  assert.equal(redirect.headers.get('location'), '/api/file')
  assert.equal((await fetch(origin + '/api/external', { redirect: 'manual' })).status, 502)
  assert.equal((await fetch(origin + '/api/auth/login', { headers: { origin: 'https://other.example' } })).status, 403)
  assert.equal((await fetch(origin + '/api/file', { headers: { 'sec-fetch-site': 'cross-site' } })).status, 403)
})

test('connection configuration defaults locally and supports environment overrides', async t => {
  const { dir } = await fixture(t)
  const file = path.join(dir, 'settings.json')
  assert.deepEqual(loadConfig(file, {}), { apiUrl: 'http://127.0.0.1:8000', centrifugoUrl: 'ws://127.0.0.1:8001/connection/websocket' })
  assert.deepEqual(loadConfig(file, { SVYAZKA_API_URL: 'https://server.example', SVYAZKA_CENTRIFUGO_URL: 'wss://server.example/ws' }), { apiUrl: 'https://server.example', centrifugoUrl: 'wss://server.example/ws' })
  assert.throws(() => loadConfig(file, { SVYAZKA_API_URL: 'file:///etc/passwd' }))
  assert.throws(() => loadConfig(file, { SVYAZKA_API_URL: 'http://localhost/path' }))
})
