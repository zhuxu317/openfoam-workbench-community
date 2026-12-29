class EventEmitter {
  constructor() {
    this.listeners = new Set()
    this.event = (listener) => {
      this.listeners.add(listener)
      return { dispose: () => this.listeners.delete(listener) }
    }
  }

  fire(value) {
    for (const listener of this.listeners) listener(value)
  }

  dispose() {
    this.listeners.clear()
  }
}


const executedCommands = []
const openedDocuments = []
const shownDocuments = []
const fileSystemWatchers = []

function fileSystemWatcher(pattern) {
  const handlers = { create: [], change: [], delete: [] }
  const watcher = {
    pattern,
    handlers,
    onDidCreate: (handler) => handlers.create.push(handler),
    onDidChange: (handler) => handlers.change.push(handler),
    onDidDelete: (handler) => handlers.delete.push(handler),
    dispose: () => undefined,
    fire: (kind, uri) => handlers[kind].forEach((handler) => handler(uri)),
  }
  fileSystemWatchers.push(watcher)
  return watcher
}


module.exports = {
  EventEmitter,
  Uri: {
    file: (fsPath) => ({ fsPath }),
  },
  RelativePattern: class RelativePattern {
    constructor(base, pattern) {
      this.base = base
      this.pattern = pattern
    }
  },
  workspace: {
    isTrusted: true,
    workspaceFolders: [],
    openTextDocument: async (uri) => {
      openedDocuments.push(uri)
      return { uri }
    },
    createFileSystemWatcher: fileSystemWatcher,
    getConfiguration: () => ({
      get: (_name, fallback) => process.env.PREPFOAM_SMOKE_BACKEND_URL || fallback,
    }),
  },
  window: {
    showErrorMessage: async () => undefined,
    showTextDocument: async (document, options) => {
      shownDocuments.push({ document, options })
      return undefined
    },
  },
  commands: {
    executedCommands,
    executeCommand: async (...args) => {
      executedCommands.push(args)
      return undefined
    },
  },
  openedDocuments,
  shownDocuments,
  fileSystemWatchers,
}
