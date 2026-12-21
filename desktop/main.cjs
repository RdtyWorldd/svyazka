'use strict'
const { app, BrowserWindow, Menu, dialog, shell } = require('electron')
const path = require('node:path')
const { startServer } = require('./server.cjs')
const { loadConfig } = require('./config.cjs')
let localServer
let window
let config
let configFile

function openWindow() {
  if (window) { window.focus(); return }
  window = new BrowserWindow({
    title: 'Связка', width: 1280, height: 800, minWidth: 850, minHeight: 600, show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      additionalArguments: [`--svyazka-centrifugo=${config.centrifugoUrl}`],
      contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true,
    },
  })
  const ownOrigin = url => { try { return new URL(url).origin === localServer.origin } catch { return false } }
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('will-navigate', (event, url) => { if (!ownOrigin(url)) event.preventDefault() })
  window.webContents.on('will-redirect', (event, url) => { if (!ownOrigin(url)) event.preventDefault() })
  window.webContents.session.setPermissionRequestHandler((contents, permission, callback, details) => {
    callback(contents === window?.webContents && permission === 'notifications' && ownOrigin(details.requestingUrl || contents.getURL()))
  })
  window.webContents.session.setPermissionCheckHandler((contents, permission, requestingOrigin) =>
    contents === window?.webContents && permission === 'notifications' && ownOrigin(requestingOrigin))
  window.once('ready-to-show', () => window?.show())
  window.on('closed', () => { window = null })
  window.loadURL(localServer.origin).catch(error => dialog.showErrorBox('Связка', error.message))
}

function setupMenu() {
  const settings = {
    label: 'Настройки подключения', click: async () => {
      const error = await shell.openPath(configFile)
      if (error) dialog.showErrorBox('Настройки подключения', error)
      else dialog.showMessageBox({ type: 'info', message: 'Измените адреса в открывшемся конфигурационном файле и перезапустите приложение.' })
    },
  }
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
    { label: 'Приложение', submenu: [settings, { type: 'separator' }, { role: 'quit', label: 'Выход' }] },
    { role: 'editMenu', label: 'Правка' },
    { label: 'Вид', submenu: [{ role: 'reload', label: 'Обновить' }, { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { role: 'togglefullscreen' }] },
  ]))
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => { if (window?.isMinimized()) window.restore(); window?.focus() })
  app.whenReady().then(async () => {
    configFile = path.join(app.getPath('userData'), 'desktop-settings.json')
    config = loadConfig(configFile)
    localServer = await startServer({ dist: app.isPackaged ? path.join(process.resourcesPath, 'frontend') : path.join(__dirname, '../frontend/dist'), apiUrl: config.apiUrl })
    setupMenu()
    openWindow()
    app.on('activate', openWindow)
  }).catch(error => { dialog.showErrorBox('Ошибка запуска Связки', `${error.message}\n${configFile || ''}`); app.quit() })
  app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit() })
  app.on('before-quit', () => { void localServer?.close() })
}
