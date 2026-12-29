import assert from 'node:assert/strict'
import { promises as fs } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

import {
  discoverWorkspaceRootCases,
  isLoadableCaseRoot,
  resolveCaseSelection,
} from '../src/caseDiscovery'


async function temporaryRoots(count: number): Promise<{ root: string; folders: string[] }> {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-discovery-'))
  const folders = []
  for (let index = 0; index < count; index += 1) {
    const folder = path.join(root, `workspace-${index + 1}`)
    await fs.mkdir(folder)
    folders.push(folder)
  }
  return { root, folders }
}


async function makeValidCase(folder: string): Promise<void> {
  await fs.mkdir(path.join(folder, 'constant'))
  await fs.mkdir(path.join(folder, 'system'))
  await fs.writeFile(path.join(folder, 'system', 'controlDict'), 'FoamFile {}\n')
}


test('zero workspace cases produces a clear unselected state', async () => {
  const fixture = await temporaryRoots(2)
  try {
    assert.deepEqual(await discoverWorkspaceRootCases(fixture.folders), [])
    assert.deepEqual(resolveCaseSelection([]), { candidates: [], needsQuickPick: false })
    assert.equal(resolveCaseSelection([], '/unrelated/global/case').selected, undefined)
  } finally {
    await fs.rm(fixture.root, { recursive: true, force: true })
  }
})


test('a valid root requires constant and system/controlDict but not 0', async () => {
  const fixture = await temporaryRoots(1)
  try {
    await makeValidCase(fixture.folders[0])
    assert.equal(await isLoadableCaseRoot(fixture.folders[0]), true)
    const candidates = await discoverWorkspaceRootCases(fixture.folders)
    const selection = resolveCaseSelection(candidates)
    assert.equal(candidates.length, 1)
    assert.equal(selection.selected, candidates[0])
    assert.equal(selection.needsQuickPick, false)
  } finally {
    await fs.rm(fixture.root, { recursive: true, force: true })
  }
})


test('multiple valid workspace roots require Quick Pick unless a revalidated workspace choice exists', async () => {
  const fixture = await temporaryRoots(2)
  try {
    await Promise.all(fixture.folders.map(makeValidCase))
    const candidates = await discoverWorkspaceRootCases(fixture.folders)
    assert.equal(candidates.length, 2)
    assert.equal(resolveCaseSelection(candidates).needsQuickPick, true)
    assert.equal(resolveCaseSelection(candidates, candidates[1]).selected, candidates[1])
    assert.equal(resolveCaseSelection(candidates, '/unrelated/workspace/case').needsQuickPick, true)
  } finally {
    await fs.rm(fixture.root, { recursive: true, force: true })
  }
})


test('invalid roots and nested cases are not discovered', async () => {
  const fixture = await temporaryRoots(2)
  try {
    await fs.mkdir(path.join(fixture.folders[0], 'constant'))
    const nested = path.join(fixture.folders[1], 'nested-case')
    await fs.mkdir(nested)
    await makeValidCase(nested)
    assert.equal(await isLoadableCaseRoot(fixture.folders[0]), false)
    assert.equal(await isLoadableCaseRoot(fixture.folders[1]), false)
    assert.deepEqual(await discoverWorkspaceRootCases(fixture.folders), [])
  } finally {
    await fs.rm(fixture.root, { recursive: true, force: true })
  }
})
