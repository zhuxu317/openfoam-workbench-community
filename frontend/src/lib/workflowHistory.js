import { ref } from 'vue'

/**
 * Keep workflow history mechanics independent from App.vue.
 * The caller owns snapshot application and the user-facing dirty state;
 * this module only manages bounded undo/redo stacks and suspension guards.
 */
export function useWorkflowHistory({ clone, limit = 60 } = {}) {
  if (typeof clone !== 'function') throw new TypeError('workflow history requires a clone function')

  const undoStack = ref([])
  const redoStack = ref([])
  const suspended = ref(false)

  function withSuspended(callback) {
    suspended.value = true
    try {
      return callback()
    } finally {
      suspended.value = false
    }
  }

  function record(snapshot) {
    if (suspended.value) return false
    undoStack.value.push(clone(snapshot))
    if (undoStack.value.length > limit) undoStack.value.shift()
    redoStack.value = []
    return true
  }

  function undo(currentSnapshot) {
    const snapshot = undoStack.value.pop()
    if (snapshot === undefined) return null
    redoStack.value.push(clone(currentSnapshot))
    return clone(snapshot)
  }

  function redo(currentSnapshot) {
    const snapshot = redoStack.value.pop()
    if (snapshot === undefined) return null
    undoStack.value.push(clone(currentSnapshot))
    return clone(snapshot)
  }

  function clear() {
    undoStack.value = []
    redoStack.value = []
  }

  return {
    undoStack,
    redoStack,
    suspended,
    withSuspended,
    record,
    undo,
    redo,
    clear,
  }
}