import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'


const tree = fs.readFileSync(new URL('../src/components/TreeNav.vue', import.meta.url), 'utf8')
const dispatcher = fs.readFileSync(new URL('../src/lib/agent_dispatcher.js', import.meta.url), 'utf8')


test('Monitor keeps only overview and annotation as unconditional entries', () => {
  assert.match(tree, /<button(?![^>]*\bv-if=)[^>]*@click="pick\('monitor_overview'\)"/)
  assert.match(tree, /<button @click="pick\('monitor_annotate'\)"/)
  assert.match(tree, /v-if="showMonitorXsections" data-testid="monitor-xsections-node"/)
  assert.match(tree, /v-if="showMonitorPatches" data-testid="monitor-patches-node"/)
  assert.match(tree, /v-if="showMonitorProbes" data-testid="monitor-probes-node"/)
  assert.match(tree, /v-if="showMonitorVolumes" data-testid="monitor-volumes-node"/)
  assert.match(tree, /v-if="showMonitorClouds" data-testid="monitor-clouds-node"/)
  assert.match(tree, /v-if="showMonitorIsos" data-testid="monitor-isos-node"/)
  assert.match(tree, /v-if="showMonitorSnapshots" data-testid="monitor-snapshots-node"/)
  assert.match(tree, /data-testid="monitor-add-menu"/)
  assert.match(tree, /addMonitorNode\('probes'\)/)
  assert.match(tree, /addMonitorNode\('snapshots'\)/)
})


test('AI-created monitor data controls the same progressive tree nodes', () => {
  assert.match(tree, /optionalMonitorNodes\.probes \|\| monitorCounts\.value\.probes > 0/)
  assert.match(tree, /optionalMonitorNodes\.patches \|\| monitorCounts\.value\.pm > 0/)
  assert.match(tree, /optionalMonitorNodes\.snapshots \|\| Boolean\(props\.workflow\.snapshots\?\.enabled\)/)
  assert.match(dispatcher, /case 'add_probe':[\s\S]*?probes: \[\.\.\.\(ms\.probes \|\| \[\]\),/)
  assert.match(dispatcher, /case 'add_cross_section':[\s\S]*?cross_sections: \[\.\.\.\(ms\.cross_sections \|\| \[\]\), cs\]/)
  assert.match(dispatcher, /case 'enable_volume_snapshots':[\s\S]*?snapshots: \{ enabled: true,/)
})


test('Initial Conditions follows Solver and progressively reveals localized regions', () => {
  const solverIndex = tree.indexOf('<!-- ========== SOLVER ========== -->')
  const initialIndex = tree.indexOf('<!-- ========== INITIAL CONDITIONS ========== -->')
  const monitorIndex = tree.indexOf('<!-- ========== MONITOR ========== -->')

  assert.ok(solverIndex >= 0 && solverIndex < initialIndex)
  assert.ok(initialIndex < monitorIndex)
  assert.doesNotMatch(tree, /pick\('ic_overview'\)/)
  assert.match(tree, /<button @click="pick\('ic_defaults'\)"/)
  assert.match(tree, /v-if="showIcRegions" data-testid="ic-regions-node"/)
  assert.match(tree, /optionalIcNodes\.regions \|\| icCounts\.value\.regions > 0/)
  assert.match(tree, /data-testid="ic-add-menu"/)
  assert.match(tree, /addIcNode\('regions'\)/)
  assert.match(dispatcher, /case 'add_ic_region':[\s\S]*?regions: \[\.\.\.\(ic\.regions \|\| \[\]\), region\]/)
})
