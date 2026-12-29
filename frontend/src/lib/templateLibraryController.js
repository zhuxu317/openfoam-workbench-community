import { computed, ref, watch } from 'vue'
import { useCaseCreation } from './caseCreation.js'
import { ALL_GALLERY_FILTER, filterGalleryEntries, galleryCompatibility,
  galleryDetails, galleryEntries, galleryFilterOptions, galleryVersion } from '../utils/exampleCaseGallery.js'
import { projectTemplates } from '../utils/projectTemplates.js'

const pitzDailyCover = new URL('../assets/template-covers/pitzDaily.svg', import.meta.url).href

// Catalog/creation orchestration is independent of mesh rendering and Case hydration.
export function useTemplateLibrary({ api: axios, beforeImport, openCase, onImported, pickError, host = { enabled: false, post: () => {} } }) {
  // Catalog state is fetched only when the library is opened.

  const templates = ref([])
  const hiddenBuiltinTemplates = ref([])
  const galleryCatalogFilters = ref({ openfoam_versions: [], foam_distributions: [], solvers: [] })
  const tplBusy = ref('')
  const tplError = ref('')
  const catalogLoading = ref(false)
  let catalogSequence = 0
  const galleryTargetVersion = ref(ALL_GALLERY_FILTER)
  const gallerySourceVersion = ref(ALL_GALLERY_FILTER)
  const galleryFoamFilter = ref(ALL_GALLERY_FILTER)
  const gallerySolverFilter = ref(ALL_GALLERY_FILTER)
  const galleryContext = ref(null)
  const galleryManager = ref({
    open: false,
    sourceType: 'case',
    sourcePath: '',
    title: '',
    cases: [],
    customTutorial: false,
    busy: false,
    error: '',
  })
  const galleryCopy = ref({ open: false, template: null, name: '', preset: '', busy: false, error: '' })
  const guideReferences = ref({loading:false,items:[],error:''})
  let referenceSequence=0
  watch(()=>[galleryCopy.value.open,galleryCopy.value.preset],async([open,preset])=>{
    const sequence=++referenceSequence
    guideReferences.value={loading:Boolean(open),items:[],error:''}
    if(!open)return
    try{
      const {data}=await axios.get('/api/case/guide/references',{params:{preset}})
      if(sequence===referenceSequence)guideReferences.value={loading:false,items:data.references || [],error:''}
    }catch{
      if(sequence===referenceSequence)guideReferences.value={loading:false,items:[],error:'Reference catalog unavailable. You can still create the Case and open its guide later.'}
    }
  })
  const tutorialSourceConfig = ref({ roots: [], cases_root: '', destination_roots: [], default_source: '', tutorials: [] })
  const tutorialInit = ref({
    starter: null,
    open: false,
    sourcePath: '',
    caseName: 'tutorial_case',
    destinationParent: '',
    tutorialListOpen: false,
    destinationPanelOpen: false,
    customSource: false,
    busy: '',
    error: '',
    descriptor: null,
  })
  const knownTutorials = computed(() => {
    if (tutorialSourceConfig.value.tutorials?.length) return tutorialSourceConfig.value.tutorials
    return templates.value.filter(t => t.kind === 'openfoam_tutorial_source').map(t => ({
      label: t.name, case_name: t.name, case_path: t.case_path,
      application: t.solver || 'OpenFOAM', openfoam_version: '',
    }))
  })
  const selectedTutorialLabel = computed(() => {
    const selected = knownTutorials.value.find(item => item.case_path === tutorialInit.value.sourcePath)
    const descriptor = tutorialInit.value.descriptor
    const name = selected?.label || descriptor?.case_name || 'Custom Tutorial'
    const solver = selected?.application || descriptor?.application || 'OpenFOAM'
    return `${name} · ${solver}`
  })
  const gallerySearch = ref('')
  const exampleCaseTemplates = computed(() => galleryEntries(templates.value))
  const starterAndExampleMetadata = computed(() => [...exampleCaseTemplates.value, ...projectTemplates])
  const gallerySourceVersions = computed(() => [...new Set(
    galleryFilterOptions(starterAndExampleMetadata.value, 'openfoam_version').map(galleryVersion),
  )].sort())
  const galleryVersionOptions = computed(() => [...new Set([
    ...gallerySourceVersions.value,
    ...(galleryCatalogFilters.value.openfoam_versions || []),
  ].map(galleryVersion))].filter(version => version && version !== 'unknown').sort())
  const galleryFoamOptions = computed(() => [...new Set([
    ...galleryFilterOptions(starterAndExampleMetadata.value, 'foam_distribution'),
    ...(galleryCatalogFilters.value.foam_distributions || []),
  ])].sort())
  const gallerySolverOptions = computed(() => [...new Set([
    ...galleryFilterOptions(exampleCaseTemplates.value, 'solver'),
    ...galleryFilterOptions(projectTemplates, 'application'),
    ...(galleryCatalogFilters.value.solvers || []),
  ])].sort())
  const filters = computed(() => ({
    foam: galleryFoamFilter.value,
    solver: gallerySolverFilter.value,
    version: gallerySourceVersion.value,
  }))
  const matchingPresets = computed(() => filterGalleryEntries(projectTemplates, filters.value))
  const matchingExamples = computed(() => filterGalleryEntries(exampleCaseTemplates.value, filters.value)
    .filter(item => galleryDetails(item).toLowerCase().includes(gallerySearch.value.trim().toLowerCase())))

  async function loadTemplates() {
    const sequence = ++catalogSequence
    catalogLoading.value = true
    tplError.value = ''
    try {
      const [res, gallery] = await Promise.all([
        axios.get('/api/geometry/templates'),
        axios.get('/api/case/gallery').catch(() => null),
      ])
      if (sequence !== catalogSequence) return
      const current = new Map((gallery?.data?.user_entries || []).map(entry => [entry.key, entry]))
      templates.value = (res.data.templates ?? []).map(template => ({
        ...template,
        ...(current.get(template.key) ? {
          solver: current.get(template.key).solver,
          openfoam_version: current.get(template.key).openfoam_version,
          foam_distribution: current.get(template.key).foam_distribution,
          source_validation_scope: current.get(template.key).source_validation_scope,
          thumbnail_url: current.get(template.key).thumbnail_url ?? template.thumbnail_url,
        } : {}),
      }))
      hiddenBuiltinTemplates.value = res.data.hidden_builtin ?? []
      galleryCatalogFilters.value = res.data.gallery_filters ?? galleryCatalogFilters.value
    } catch (e) { if (sequence === catalogSequence) tplError.value = pickError(e) }
    finally { if (sequence === catalogSequence) catalogLoading.value = false }
  }

  function compatibilityForTemplate(template) {
    return galleryCompatibility(template, galleryTargetVersion.value)
  }

  function versionFilterLabel(version) {
    return String(version || '').replace(/^OpenFOAM-/, '')
  }

  function openGalleryContext(event, template) {
    galleryContext.value = {
      template,
      x: Math.min(event.clientX, window.innerWidth - 230),
      y: Math.min(event.clientY, window.innerHeight - 150),
    }
  }

  function closeGalleryContextOnOutsidePointer(event) {
    if (!galleryContext.value) return
    if (event.target?.closest?.('[data-gallery-context-menu]')) return
    galleryContext.value = null
  }

  async function setGalleryFavorite(template, favorite = !template.favorite) {
    tplError.value = ''
    try {
      if (template.origin === 'builtin') {
        await axios.post('/api/case/gallery/favorite', {
          entry_key: template.key,
          favorite,
          builtin: true,
        })
      } else {
        await axios.patch(`/api/case/gallery/${encodeURIComponent(template.key)}/favorite`, { favorite })
      }
      galleryContext.value = null
      await loadTemplates()
    } catch (error) {
      tplError.value = pickError(error)
    }
  }

  async function removeGalleryTemplate(template) {
    const verb = template.origin === 'user' ? 'Remove this entry from Example Cases?' : 'Hide this built-in Tutorial from Example Cases?'
    if (!window.confirm(`${verb}\n\nThe Case files will not be deleted.`)) return
    tplError.value = ''
    try {
      await axios.delete(`/api/case/gallery/${encodeURIComponent(template.key)}`, {
        params: { builtin: template.origin === 'builtin' },
      })
      galleryContext.value = null
      await loadTemplates()
    } catch (error) {
      tplError.value = pickError(error)
    }
  }

  async function restoreGalleryTemplate(key) {
    try {
      await axios.post(`/api/case/gallery/${encodeURIComponent(key)}/restore`)
      await loadTemplates()
    } catch (error) {
      galleryManager.value.error = pickError(error)
    }
  }

  async function openGalleryManager() {
    galleryManager.value.open = true
    galleryManager.value.error = ''
    galleryManager.value.busy = true
    try {
      const { data } = await axios.get('/api/case/list')
      galleryManager.value.cases = data.cases || []
      if (!galleryManager.value.sourcePath) {
        galleryManager.value.sourcePath = galleryManager.value.cases[0]?.path || ''
      }
      if (!tutorialSourceConfig.value.tutorials?.length) await loadTutorialSourceConfig()
    } catch (error) {
      galleryManager.value.error = pickError(error)
    } finally {
      galleryManager.value.busy = false
    }
  }

  function closeGalleryManager() {
    if (galleryManager.value.busy) return
    galleryManager.value.open = false
    galleryManager.value.error = ''
  }

  const creation = useCaseCreation({ api: axios, key: 'ofw:pending-template-creation',
    onCreated: (data, context) => loadCaseThroughWorkspace(data.path, context) })
  if (creation.pending.value) {
    galleryCopy.value = { open: true, template: { name: creation.pending.value.name },
      name: creation.pending.value.name, preset: creation.pending.value.preset, busy: false, error: '' }
  }
  function openGalleryCopy(template) {
    if (creation.pending.value) { galleryCopy.value.open = true; return }
    if (template.importSource) {
      if (host.enabled) {
        host.post({ type: 'prepfoam:new-case', templateKey: 'initialize_from_tutorial' })
        return
      }
      inspectionSequence++
      Object.assign(tutorialInit.value, {
        open: true, starter: template, sourcePath: '', caseName: template.key + '_case',
        tutorialListOpen: false, destinationPanelOpen: false, customSource: true,
        descriptor: null, busy: '', error: '',
      })
      return
    }
    const base = String(template.case_path?.split('/').pop() || template.key || template.name || 'example')
      .replace(/[^A-Za-z0-9_-]/g, '_').slice(0, 55)
    galleryCopy.value = { open: true, template, name: `${base}_copy`,
      preset: template.preset || 'clone-inputs', busy: false, error: '' }
  }
  function closeGalleryCopy() {
    if (!galleryCopy.value.busy) galleryCopy.value.open = false
  }
  async function createGalleryCopy(checkOnly = false) {
    const copy = galleryCopy.value
    if (copy.busy) return
    const context = await beforeImport()
    if (!context) return
    copy.busy = true
    copy.error = ''
    try {
      let result
      if (checkOnly) result = await creation.check(context)
      else {
        let request = creation.pending.value
        if (!request) {
          request = { ...copy.template.request, name: copy.name.trim(), preset: copy.preset }
          if (copy.preset === 'clone-inputs') {
            const { data: source } = await axios.get('/api/codex-bridge/binding', {
              params: { case_path: copy.template.case_path }, headers: { 'X-Workbench-UI': '1' } })
            request = { ...request, include_mesh: true, source_case_id: source.case_id, source_revision: source.revision }
          }
        }
        result = await creation.create(request, context)
      }
      copy.error = creation.error.value
      if (result) copy.open = false
    } catch (error) { copy.error = pickError(error) }
    finally { copy.busy = false }
  }

  function selectGallerySourceType(sourceType) {
    galleryManager.value.sourceType = sourceType
    galleryManager.value.customTutorial = false
    galleryManager.value.title = ''
    galleryManager.value.error = ''
    galleryManager.value.sourcePath = sourceType === 'case'
      ? galleryManager.value.cases[0]?.path || ''
      : knownTutorials.value[0]?.case_path || ''
  }

  async function addGalleryTemplate() {
    const sourcePath = galleryManager.value.sourcePath.trim()
    if (!sourcePath) {
      galleryManager.value.error = 'Select a Case or enter a server Tutorial path.'
      return
    }
    galleryManager.value.busy = true
    galleryManager.value.error = ''
    try {
      await axios.post('/api/case/gallery', {
        source_type: galleryManager.value.sourceType,
        source_path: sourcePath,
        title: galleryManager.value.title.trim() || null,
      })
      await loadTemplates()
      galleryManager.value.open = false
    } catch (error) {
      galleryManager.value.error = pickError(error)
    } finally {
      galleryManager.value.busy = false
    }
  }

  async function loadTutorialSourceConfig() {
    if (host.enabled) return
    try {
      const { data } = await axios.get('/api/case/tutorial/sources')
      tutorialSourceConfig.value = data
      tutorialInit.value.destinationParent ||= data.cases_root || ''
      if (!tutorialInit.value.sourcePath) {
        const first = data.tutorials?.[0]
        if (first) chooseTutorialSource(first)
        else tutorialInit.value.sourcePath = data.default_source || ''
      }
    } catch { /* the initializer displays the API error when used */ }
  }

  function chooseTutorialSource(tpl) {
    tutorialInit.value.sourcePath = tpl.case_path
    const label = tpl.label || tpl.name || tpl.case_name || 'tutorial'
    tutorialInit.value.caseName = `${label.replace(/[^A-Za-z0-9_.-]+/g, '_')}_case`
    tutorialInit.value.descriptor = tpl.source_fingerprint ? tpl : null
    tutorialInit.value.tutorialListOpen = false
    tutorialInit.value.customSource = false
    tutorialInit.value.error = ''
    if (!tutorialInit.value.descriptor) void inspectTutorialSource()
  }

  function useCustomTutorialPath() {
    tutorialInit.value.customSource = true
    tutorialInit.value.tutorialListOpen = false
    tutorialInit.value.descriptor = null
    tutorialInit.value.error = ''
  }

  function closeTutorialInitializer() {
    if (tutorialInit.value.busy) return
    tutorialInit.value.open = false
    tutorialInit.value.starter = null
    tutorialInit.value.error = ''
  }

  let inspectionSequence = 0
  async function inspectTutorialSource() {
    const sequence = ++inspectionSequence
    const source = tutorialInit.value.sourcePath.trim()
    tutorialInit.value.busy = 'inspect'
    tutorialInit.value.error = ''
    tutorialInit.value.descriptor = null
    try {
      const { data } = await axios.post('/api/case/tutorial/inspect', {
        source_case_path: source,
      })
      if (sequence !== inspectionSequence || tutorialInit.value.sourcePath.trim() !== source) return
      tutorialInit.value.descriptor = data
      if (tutorialInit.value.caseName === 'tutorial_case') {
        tutorialInit.value.caseName = `${data.case_name.replace(/[^A-Za-z0-9_.-]+/g, '_')}_case`
      }
    } catch (error) {
      if (sequence === inspectionSequence) tutorialInit.value.error = pickError(error)
    } finally {
      if (sequence === inspectionSequence) tutorialInit.value.busy = ''
    }
  }

  async function loadCaseThroughWorkspace(casePath, context) {
    const loaded = await openCase(casePath, context)
    if (loaded) onImported()
    return loaded
  }

  async function initializeTutorialCase() {
    const sourcePath = tutorialInit.value.sourcePath.trim()
    const caseName = tutorialInit.value.caseName.trim()
    if (!sourcePath || !caseName) {
      tutorialInit.value.error = 'Both the server Tutorial path and new Case name are required.'
      return
    }
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(caseName)) {
      tutorialInit.value.error = 'Case name may use only letters, numbers, dots, underscores and hyphens.'
      return
    }
    const context = await beforeImport()
    if (!context) return
    tutorialInit.value.busy = 'initialize'
    tutorialInit.value.error = ''
    try {
      const { data } = await axios.post('/api/case/tutorial/initialize', {
        source_case_path: sourcePath,
        case_name: caseName,
        destination_parent: tutorialInit.value.destinationParent.trim() || null,
      })
      await loadCaseThroughWorkspace(data.case_path, context)
      tutorialInit.value.open = false
    } catch (error) {
      tutorialInit.value.error = pickError(error)
    } finally {
      tutorialInit.value.busy = ''
    }
  }

  function tutorialCoverSrc(tpl) {
    const url = tpl.thumbnail_url || ''
    if (/^\/(?!\/)[^?#]+\.(?:png|webp|jpe?g|gif)(?:\?[^#]*)?$/i.test(url)
      || /^\/case\/gallery\/cover\/user_case_[0-9a-f]{16}(?:\?v=[0-9a-f]{12})?$/.test(url)) {
      return `/api${url}`
    }
    if (tpl.kind === 'openfoam_tutorial_source' && tpl.key === 'openfoam-v2206-incompressible-simplefoam-pitzdaily' &&
      ['OpenFOAM-v2206', 'OpenFOAM-v2306'].includes(galleryVersion(tpl.openfoam_version))) {
      return pitzDailyCover
    }
    return ''
  }

  async function useTemplate(tpl) {
    if (tplBusy.value) return
    const compatibility = compatibilityForTemplate(tpl)
    if (compatibility.warning && !window.confirm(`${compatibility.detail}\n\nContinue with this Case?`)) return
    if (tpl.kind === 'user_case') {
      openGalleryCopy(tpl)
      return
    }
    if (['user_tutorial', 'openfoam_tutorial_source'].includes(tpl.kind)) {
      if (host.enabled) {
        host.post({
          type: 'prepfoam:new-case',
          templateKey: 'initialize_from_tutorial',
          tutorialSource: tpl.case_path,
        })
        return
      }
      tutorialInit.value.starter = null
      chooseTutorialSource({
        case_path: tpl.case_path,
        case_name: tpl.name,
        label: tpl.name,
        application: tpl.solver,
        openfoam_version: tpl.openfoam_version,
      })
      tutorialInit.value.open = true
      return
    }
    if (host.enabled) {
      host.post({ type: 'prepfoam:new-case', templateKey: tpl.key })
      return
    }
    if (tpl.kind === 'openfoam_tutorial') {
      const context = await beforeImport()
      if (!context) return
      tplBusy.value = tpl.key
      tplError.value = ''
      try {
        const created = await axios.post('/api/geometry/tutorial/create_working_copy', {
          template_key: tpl.key,
          case_name: `${tpl.key}_case`,
        }, { timeout: 120_000 })
        await loadCaseThroughWorkspace(created.data.case_path, context)
      } catch (e) {
        tplError.value = pickError(e)
      } finally {
        tplBusy.value = ''
      }
      return
    }
  }


  return { templates, hiddenBuiltinTemplates, catalogLoading, tplError, tplBusy, gallerySearch, galleryTargetVersion, gallerySourceVersion, galleryFoamFilter, gallerySolverFilter, galleryContext, galleryManager, galleryCopy, guideReferences, tutorialSourceConfig, tutorialInit, knownTutorials, selectedTutorialLabel, gallerySourceVersions, galleryVersionOptions, galleryFoamOptions, gallerySolverOptions, matchingPresets, matchingExamples, loadTemplates, compatibilityForTemplate, versionFilterLabel, openGalleryContext, closeGalleryContextOnOutsidePointer, setGalleryFavorite, removeGalleryTemplate, restoreGalleryTemplate, openGalleryManager, closeGalleryManager, openGalleryCopy, closeGalleryCopy, createGalleryCopy, selectGallerySourceType, addGalleryTemplate, loadTutorialSourceConfig, chooseTutorialSource, useCustomTutorialPath, closeTutorialInitializer, inspectTutorialSource, initializeTutorialCase, tutorialCoverSrc, useTemplate, creation }
}
