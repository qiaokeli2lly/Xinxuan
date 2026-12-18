const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('petAPI', {
  setMousePassthrough: (ignore) => ipcRenderer.send('mouse-passthrough', ignore),
  reportOpaque: (opaque) => ipcRenderer.send('pet-opaque', opaque),
  onCursor: (callback) => {
    const handler = (_event, data) => callback(data);
    ipcRenderer.on('pet-cursor', handler);
    return () => ipcRenderer.removeListener('pet-cursor', handler);
  },
  dragStart: () => ipcRenderer.send('drag-start'),
  dragEnd: () => ipcRenderer.send('drag-end'),
  zoomBy: (delta) => ipcRenderer.send('zoom-request', { delta }),
  showContextMenu: () => ipcRenderer.send('pet-context-menu'),
  logTouch: (payload) => ipcRenderer.send('touch-log', payload),
  onZoomChanged: (callback) => {
    const handler = (_event, value) => callback(value);
    ipcRenderer.on('pet-zoom-changed', handler);
    return () => ipcRenderer.removeListener('pet-zoom-changed', handler);
  },
  onResetView: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('pet-reset-view', handler);
    return () => ipcRenderer.removeListener('pet-reset-view', handler);
  },
  quit: () => ipcRenderer.send('quit'),
  modelReady: () => ipcRenderer.send('model-ready'),
  onState: (callback) => {
    const handler = (_event, data) => callback(data);
    ipcRenderer.on('pet-state', handler);
    return () => ipcRenderer.removeListener('pet-state', handler);
  },
  onAction: (callback) => {
    const handler = (_event, actionId) => callback(actionId);
    ipcRenderer.on('pet-action', handler);
    return () => ipcRenderer.removeListener('pet-action', handler);
  },
  onInstallAction: (callback) => {
    const handler = (_event, recipe) => callback(recipe);
    ipcRenderer.on('pet-install-action', handler);
    return () => ipcRenderer.removeListener('pet-install-action', handler);
  },
  onRemoveAction: (callback) => {
    const handler = (_event, actionId) => callback(actionId);
    ipcRenderer.on('pet-remove-action', handler);
    return () => ipcRenderer.removeListener('pet-remove-action', handler);
  },
  onSpeak: (callback) => {
    const handler = (_event, text) => callback(text);
    ipcRenderer.on('pet-speak', handler);
    return () => ipcRenderer.removeListener('pet-speak', handler);
  },
  onSpeakAudio: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on('pet-speak-audio', handler);
    return () => ipcRenderer.removeListener('pet-speak-audio', handler);
  },
  onSpeechEvent: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on('pet-speech-event', handler);
    return () => ipcRenderer.removeListener('pet-speech-event', handler);
  },
  onEmotion: (callback) => {
    const handler = (_event, data) => callback(data);
    ipcRenderer.on('pet-emotion', handler);
    return () => ipcRenderer.removeListener('pet-emotion', handler);
  },
  onMusicPlay: (callback) => {
    const handler = (_event, data) => callback(data);
    ipcRenderer.on('pet-music-play', handler);
    return () => ipcRenderer.removeListener('pet-music-play', handler);
  },
  onMusicStop: (callback) => {
    const handler = () => callback();
    ipcRenderer.on('pet-music-stop', handler);
    return () => ipcRenderer.removeListener('pet-music-stop', handler);
  },
});
