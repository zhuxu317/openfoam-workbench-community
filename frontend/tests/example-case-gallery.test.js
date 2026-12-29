import assert from 'node:assert/strict'
import test from 'node:test'

import {
  ALL_GALLERY_FILTER,
  filterGalleryEntries,
  galleryBadge,
  galleryCompatibility,
  galleryDetails,
  galleryFilterOptions,
} from '../src/utils/exampleCaseGallery.js'


const entries = [
  {
    key: 'rack', kind: 'user_case', source_type: 'case', solver: 'fireFoam',
    foam_distribution: 'FM FireFOAM', openfoam_version: 'OpenFOAM-v2306',
  },
  {
    key: 'panels', kind: 'openfoam_tutorial', source_type: 'tutorial', solver: 'fireFoam',
    foam_distribution: 'OpenFOAM', openfoam_version: 'OpenFOAM-v2206',
  },
  {
    key: 'pitz', kind: 'openfoam_tutorial', source_type: 'tutorial', solver: 'simpleFoam',
    foam_distribution: 'OpenFOAM', openfoam_version: 'OpenFOAM-v2206',
  },
]


test('distribution and solver filters remain independent', () => {
  assert.deepEqual(
    filterGalleryEntries(entries, { foam: 'OpenFOAM', solver: 'fireFoam' }).map(item => item.key),
    ['panels'],
  )
  assert.deepEqual(
    filterGalleryEntries(entries, { foam: 'FM FireFOAM', solver: ALL_GALLERY_FILTER }).map(item => item.key),
    ['rack'],
  )
  assert.deepEqual(galleryFilterOptions(entries, 'solver'), ['fireFoam', 'simpleFoam'])
})

test('target version warns without filtering cross-version cases', () => {
  const visible = filterGalleryEntries(entries, {
    foam: ALL_GALLERY_FILTER,
    solver: 'fireFoam',
  })
  assert.deepEqual(visible.map(item => item.key), ['rack', 'panels'])
  assert.equal(galleryCompatibility(visible[0], 'OpenFOAM-v2306').warning, false)
  assert.equal(galleryCompatibility(visible[1], 'OpenFOAM-v2306').warning, true)
  assert.equal(galleryCompatibility(visible[1], 'OpenFOAM-v2306').label, 'Possible version conflict')
})

test('source version composes with distribution and solver and accepts the native version spelling', () => {
  const native = { ...entries[0], openfoam_version: 'v2306' }
  assert.deepEqual(filterGalleryEntries([native, ...entries.slice(1)], {
    version: 'OpenFOAM-v2306', foam: 'FM FireFOAM', solver: 'fireFoam',
  }), [native])
  assert.equal(galleryCompatibility(native, 'OpenFOAM-v2306').warning, false)
})

test('tutorial provenance remains available in cover fallback and hover details', () => {
  assert.equal(galleryBadge(entries[1]), 'Tutorial')
  assert.equal(galleryBadge(entries[0]), 'Case')
})

test('compact cards retain source and version details without changing entry identity', () => {
  const entry = { ...entries[1], name: 'Panels', caption: 'Demonstration only.' }
  assert.equal(galleryDetails(entry), 'Panels\nTutorial · OpenFOAM-v2206 · OpenFOAM · fireFoam\nDemonstration only.')
  assert.equal(entry.key, 'panels')
  assert.equal(galleryDetails({ name: 'Imported Case' }), 'Imported Case\nCase')
})
