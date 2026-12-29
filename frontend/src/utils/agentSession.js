export const VISIBLE_AGENT_ACTIVITY = new Set([
  'command',
  'file.change',
  'tool.status',
  'turn.error',
  'thread.created',
  'thread.recovered',
  'thread.forked',
  'terminal.session.started',
  'terminal.session.ended',
  'turn.taken_over',
  'turn.started',
  'turn.complete',
])


export function emptyAgentSession(vscodeMode = false) {
  return {
    mode: vscodeMode ? 'loading' : 'ephemeral',
    shared: false,
    status: 'idle',
  }
}


export function mergeAgentSession(current, incoming) {
  if (!incoming || typeof incoming !== 'object') return current
  return {
    ...current,
    ...incoming,
    shared: Boolean(incoming.shared ?? incoming.shared_session),
  }
}


export function isSharedAgentSession(session) {
  return session?.mode === 'persistent'
    && Boolean(session?.shared ?? session?.shared_session)
}


export function canTakeOverAgentSession(session) {
  return isSharedAgentSession(session) && Boolean(session?.turn?.client)
}


export function visibleAgentActivity(events, limit = 20) {
  return (events || [])
    .filter(event => VISIBLE_AGENT_ACTIVITY.has(event?.type))
    .slice(-Math.max(1, limit))
}
