export function savePresentation({ busy, error, unsaved = [], external, filesPending, savedAt, recoveryError }) {
  const statusKey = busy ? 'common.saving' : error ? 'common.saveFailed' : unsaved.length ? 'common.unsaved'
    : external ? 'common.externalChanged' : recoveryError ? 'common.recoveryUnavailable'
      : filesPending ? 'common.filesPending' : savedAt ? 'common.savedStatus' : 'common.savedInputs'
  const status = busy ? 'Saving…' : error ? 'Save failed' : unsaved.length ? 'Unsaved changes'
    : external ? 'Saved Case changed' : recoveryError ? 'Recovery unavailable'
      : filesPending ? 'Settings saved · files pending' : savedAt ? 'Saved' : 'Saved inputs'
  const details = [error, ...unsaved, external?.message, external?.detail, recoveryError,
    filesPending ? 'Settings are saved; native files still need the existing reviewed preparation action.' : '',
    savedAt ? `Saved on server at ${savedAt}` : '',
    'Saved inputs do not certify generated files, mesh validity or simulation results.'].filter(Boolean)
  return { status, statusKey, details, review: Boolean(error || unsaved.length || external || filesPending || recoveryError) }
}
