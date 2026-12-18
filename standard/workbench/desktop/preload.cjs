const { contextBridge, ipcRenderer } = require('electron')

function on(channel, fn) {
  const listener = (_event, ...args) => fn(...args)
  ipcRenderer.on(channel, listener)
  return () => ipcRenderer.removeListener(channel, listener)
}
contextBridge.exposeInMainWorld('dataagent', {
  platform: process.platform,
  chooseRegistry: (project) => ipcRenderer.invoke('workbench:choose-registry', project),
  onQuit: (fn) => on('workbench:flush', fn),
  quitReady: () => ipcRenderer.send('workbench:flushed'),
  onAction: (fn) => on('workbench:action', fn)
})
