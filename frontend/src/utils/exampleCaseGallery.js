export const ALL_GALLERY_FILTER = 'all'

function clean(value) {
  return String(value || '').trim()
}

export function galleryEntries(templates) {
  return (templates || []).filter(template => (
    ['openfoam_tutorial', 'openfoam_tutorial_source', 'user_tutorial', 'user_case'].includes(template.kind)
  ))
}

export function galleryFilterOptions(entries, field) {
  return [...new Set(entries.map(entry => clean(entry[field])).filter(Boolean))]
    .toSorted((left, right) => left.localeCompare(right))
}

export function galleryVersion(value) {
  const version = clean(value)
  return /^v\d[\d.]*$/.test(version) ? `OpenFOAM-${version}` : version
}

export function filterGalleryEntries(entries, filters) {
  return entries.filter(entry => (
    (!filters.foam || filters.foam === ALL_GALLERY_FILTER || entry.foam_distribution === filters.foam)
    && (!filters.solver || filters.solver === ALL_GALLERY_FILTER || (entry.application ?? entry.solver) === filters.solver)
    && (!filters.version || filters.version === ALL_GALLERY_FILTER
      || galleryVersion(entry.openfoam_version) === filters.version)
  ))
}

export function galleryCompatibility(entry, targetVersion) {
  const sourceVersion = galleryVersion(entry?.openfoam_version)
  const target = galleryVersion(targetVersion)
  if (entry?.version_match === false) {
    return {
      warning: true,
      label: 'Possible version conflict',
      detail: `${sourceVersion || 'Unknown source version'} differs from the configured runtime.`,
    }
  }
  if (!target || target === ALL_GALLERY_FILTER || !sourceVersion || sourceVersion === 'unknown') {
    return { warning: false, label: '', detail: '' }
  }
  if (sourceVersion !== target) {
    return {
      warning: true,
      label: 'Possible version conflict',
      detail: `${sourceVersion} source; ${target} selected. Dictionaries may require adaptation.`,
    }
  }
  return { warning: false, label: '', detail: '' }
}

export function galleryBadge(entry) {
  if (entry?.badge_label) return entry.badge_label
  if (entry?.source_type === 'tutorial' || entry?.kind?.includes('tutorial')) return 'Tutorial'
  return 'Case'
}

export function galleryDetails(entry) {
  return [
    entry.name,
    [galleryBadge(entry), entry.openfoam_version, entry.foam_distribution, entry.solver].filter(Boolean).join(' · '),
    entry.caption,
  ].filter(Boolean).join('\n')
}
