export function canonicalCopilotCommand(value) {
  return String(value || '').trim().toLowerCase()
}


export function matchCopilotCommands(value, commands, limit = 7) {
  const input = String(value || '').trim().toLowerCase()
  if (!input.startsWith('/') || input.includes(' ')) return []
  const query = canonicalCopilotCommand(input)
  return commands
    .filter(item => canonicalCopilotCommand(item.command).startsWith(query))
    .slice(0, limit)
}
