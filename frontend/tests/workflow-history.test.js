import assert from 'node:assert/strict'
import { test } from 'node:test'
import { useWorkflowHistory } from '../src/lib/workflowHistory.js'

const clone = value => JSON.parse(JSON.stringify(value))

test('workflow history keeps bounded undo and clears redo on a new record', () => {
  const history = useWorkflowHistory({ clone, limit: 2 })
  history.record({ value: 1 })
  history.record({ value: 2 })
  history.record({ value: 3 })
  assert.deepEqual(history.undoStack.value, [{ value: 2 }, { value: 3 }])
  assert.deepEqual(history.redoStack.value, [])
  const undo = history.undo({ value: 4 })
  assert.deepEqual(undo, { value: 3 })
  assert.deepEqual(history.redoStack.value, [{ value: 4 }])
  history.record({ value: 5 })
  assert.deepEqual(history.redoStack.value, [])
})

test('undo and redo return isolated snapshots', () => {
  const history = useWorkflowHistory({ clone })
  const original = { nested: { value: 1 } }
  history.record(original)
  original.nested.value = 9
  const undo = history.undo({ nested: { value: 2 } })
  undo.nested.value = 7
  assert.deepEqual(history.redoStack.value, [{ nested: { value: 2 } }])
  const redo = history.redo({ nested: { value: 3 } })
  assert.deepEqual(redo, { nested: { value: 2 } })
})

test('suspension prevents recording while restoring a snapshot', () => {
  const history = useWorkflowHistory({ clone })
  history.withSuspended(() => {
    history.record({ value: 1 })
  })
  assert.deepEqual(history.undoStack.value, [])
  assert.equal(history.suspended.value, false)
  history.record({ value: 2 })
  history.clear()
  assert.deepEqual(history.undoStack.value, [])
  assert.deepEqual(history.redoStack.value, [])
})