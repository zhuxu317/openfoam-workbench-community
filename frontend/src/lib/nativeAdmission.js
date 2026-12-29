import { uiText } from '../i18n/index.js'

export function admissionReason(value) {
  if (value?.reason === 'reviewed_managed_native_runtime') return ''
  if (value?.reason === 'reviewed_host_policy_missing') return uiText('run.nativeAdmissionMissing')
  if (value?.state === 'resource_unavailable') return uiText('run.nativeAdmissionUnavailable')
  return value?.reason || ''
}
