import * as vscode from 'vscode'

import type { BackendClient } from './backendClient'
import type { CaseManager } from './caseManager'


export function quotePosixArgument(value: string): string {
  if (value.length === 0) return "''"
  if (/^[A-Za-z0-9_./:@%+=,-]+$/.test(value)) return value
  return "'" + value.replace(/'/g, "'\\''") + "'"
}


export function terminalCommand(argv: string[]): string {
  if (argv.length === 0) throw new Error('Codex terminal launch command is empty')
  if (argv.some((value) => value.includes('\0') || value.includes('\n') || value.includes('\r'))) {
    throw new Error('Codex terminal launch argument contains a forbidden control character')
  }
  return argv.map(quotePosixArgument).join(' ')
}


export async function openCodexTerminal(
  cases: CaseManager,
  backend: BackendClient,
  output: vscode.OutputChannel,
): Promise<void> {
  if (!vscode.workspace.isTrusted) {
    throw new Error('Trust this VS Code workspace before opening the shared Codex Case session.')
  }
  const casePath = cases.requireSelectedCase()
  const launch = await backend.codexTerminalLaunch()
  if (launch.case_path !== casePath) {
    throw new Error('Backend returned a Codex session for a different Case')
  }
  const terminal = vscode.window.createTerminal({
    name: 'Codex · ' + (vscode.workspace.name || 'prepFOAM Case'),
    cwd: casePath,
    isTransient: false,
  })
  terminal.show()
  terminal.sendText(terminalCommand(launch.argv), true)
  output.appendLine(
    '[codex] opened shared Case thread'
    + (launch.recovered ? ' (recovered into a new thread)' : ''),
  )
}
