import { promises as fs } from 'node:fs'
import path from 'node:path'


export interface CaseDiscoveryResult {
  candidates: string[]
  selected?: string
  needsQuickPick: boolean
}


export async function isLoadableCaseRoot(candidate: string): Promise<boolean> {
  const [constant, controlDict] = await Promise.all([
    fs.stat(path.join(candidate, 'constant')).catch(() => undefined),
    fs.stat(path.join(candidate, 'system', 'controlDict')).catch(() => undefined),
  ])
  return constant?.isDirectory() === true && controlDict?.isFile() === true
}


export async function discoverWorkspaceRootCases(roots: readonly string[]): Promise<string[]> {
  const candidates = []
  for (const root of roots) {
    if (await isLoadableCaseRoot(root)) candidates.push(await fs.realpath(root))
  }
  return [...new Set(candidates)].sort()
}


export function resolveCaseSelection(candidates: string[], remembered?: string): CaseDiscoveryResult {
  if (candidates.length === 0) return { candidates, needsQuickPick: false }
  if (remembered && candidates.includes(remembered)) {
    return { candidates, selected: remembered, needsQuickPick: false }
  }
  if (candidates.length === 1) {
    return { candidates, selected: candidates[0], needsQuickPick: false }
  }
  return { candidates, needsQuickPick: true }
}
