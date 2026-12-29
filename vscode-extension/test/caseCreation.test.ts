import assert from 'node:assert/strict'
import { existsSync, promises as fs } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

import {
  clearPendingTemplate,
  assertTutorialWorkspaceTrusted,
  createBlankCase,
  createCaseFromTemplate,
  readPendingTemplate,
  writePendingTemplate,
} from '../src/caseCreation'
import { isLoadableCaseRoot } from '../src/caseDiscovery'

const PITZDAILY = '/opt/openfoam-v2206/tutorials/incompressible/simpleFoam/pitzDaily'


test('Blank Case creates a directly loadable workspace root', async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-create-'))
  try {
    await createBlankCase(root)
    assert.equal(await isLoadableCaseRoot(root), true)
    assert.equal((await fs.stat(path.join(root, '0'))).isDirectory(), true)
    const controlDict = await fs.readFile(path.join(root, 'system', 'controlDict'), 'utf8')
    assert.match(controlDict, /^\/\*--------------------------------\*- C\+\+ -\*/)
    assert.match(controlDict, /Version: {2}v2206/)
    assert.match(controlDict, /FoamFile\n\{\n {4}version\s+2\.0;/)
    assert.match(controlDict, /application\s+simpleFoam/)
    assert.match(controlDict, /\/\/ \*+ \/\/$/m)
  } finally {
    await fs.rm(root, { recursive: true, force: true })
  }
})


test('case creation refuses to overwrite any existing OpenFOAM setup directory', async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-conflict-'))
  try {
    await fs.mkdir(path.join(root, 'constant'))
    await assert.rejects(() => createBlankCase(root), /constant.*already exists/)
  } finally {
    await fs.rm(root, { recursive: true, force: true })
  }
})


test('official Tutorial creation is blocked until the VS Code workspace is trusted', () => {
  assert.throws(
    () => assertTutorialWorkspaceTrusted('openfoam_tutorial_source', false),
    /trusted VS Code workspace/,
  )
  assert.doesNotThrow(() => assertTutorialWorkspaceTrusted('openfoam_tutorial_source', true))
  assert.throws(
    () => assertTutorialWorkspaceTrusted('server_tutorial', false),
    /trusted VS Code workspace/,
  )
  assert.doesNotThrow(() => assertTutorialWorkspaceTrusted('server_tutorial', true))
  assert.doesNotThrow(() => assertTutorialWorkspaceTrusted('openfoam_tutorial', false))
})


test('existing OpenFOAM templates copy setup directly into the chosen root', async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-template-'))
  const template = path.join(root, 'template')
  const target = path.join(root, 'target')
  try {
    await createBlankCase(template)
    await fs.writeFile(path.join(template, 'constant', 'transportProperties'), 'transportModel Newtonian;\n')
    await createCaseFromTemplate(target, template)
    assert.equal(await isLoadableCaseRoot(target), true)
    assert.equal(
      await fs.readFile(path.join(target, 'constant', 'transportProperties'), 'utf8'),
      'transportModel Newtonian;\n',
    )
    await fs.writeFile(path.join(template, 'system', 'blockMeshDict'), 'FoamFile {}\nvertices ();\n')
    const blockTarget = path.join(root, 'block-target')
    await createCaseFromTemplate(blockTarget, template)
    const provenance = JSON.parse(
      await fs.readFile(path.join(blockTarget, '.prepfoam', 'tutorial-source.json'), 'utf8'),
    ) as Record<string, unknown>
    assert.equal(provenance.source, 'server-tutorial-copy')
    assert.equal(typeof provenance.source_blockmesh_sha256, 'string')
    assert.equal(provenance.template_id, undefined)
  } finally {
    await fs.rm(root, { recursive: true, force: true })
  }
})


test('official v2206 pitzDaily copy carries its portable template identity', {
  skip: !existsSync(PITZDAILY),
}, async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-pitzdaily-template-'))
  const target = path.join(root, 'target')
  try {
    await createCaseFromTemplate(target, PITZDAILY)
    const provenance = JSON.parse(
      await fs.readFile(path.join(target, '.prepfoam', 'tutorial-source.json'), 'utf8'),
    ) as Record<string, unknown>
    assert.equal(provenance.template_id, 'openfoam-v2206-incompressible-simplefoam-pitzdaily')
    assert.equal(
      provenance.source_blockmesh_sha256,
      '6f1a530f010a4a97cd9feab14a37cf1579bfbfa44d223c6c5e47e79854a6a5f5',
    )
  } finally {
    await fs.rm(root, { recursive: true, force: true })
  }
})


test('AI Freeform workspace handoff uses a one-shot case-local template marker', async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-pending-template-'))
  try {
    await createBlankCase(root)
    await writePendingTemplate(root, 'ai_freeform')
    assert.equal(await readPendingTemplate(root), 'ai_freeform')
    await clearPendingTemplate(root)
    assert.equal(await readPendingTemplate(root), undefined)
    await assert.rejects(() => writePendingTemplate(root, 'unknown'), /Unsupported pending template/)
  } finally {
    await fs.rm(root, { recursive: true, force: true })
  }
})
