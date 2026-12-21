'use strict'
const { contextBridge } = require('electron')
const prefix = '--svyazka-centrifugo='
const argument = process.argv.find(arg => arg.startsWith(prefix))
contextBridge.exposeInMainWorld('svyazkaDesktop', Object.freeze({ centrifugoUrl: argument?.slice(prefix.length) || '' }))
