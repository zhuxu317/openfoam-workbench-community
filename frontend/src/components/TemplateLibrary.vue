<script setup>
import { locale, uiText, uiMessages } from '../i18n/index.js'
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { isVsCodeMode, postHostMessage } from '../lib/apiTransport'
import { AlertTriangle, BookOpen, FolderOpen, Plus, RefreshCw, Search, Star, Trash2, X } from '@lucide/vue'
import { ALL_GALLERY_FILTER, galleryDetails } from '../utils/exampleCaseGallery'
import CaseThumbnail from './CaseThumbnail.vue'
import TemplateTutorial from './TemplateTutorial.vue'
import { hasTemplateTutorial, templateTutorialScope } from '../utils/tutorialGuides.js'
import { useTemplateLibrary } from '../lib/templateLibraryController.js'
import { formatCaseRequestError } from '../lib/caseCreation.js'

const props = defineProps({ open: Boolean, beforeImport: { type: Function, required: true }, openCase: { type: Function, required: true } })
const emit = defineEmits(['close'])
const dialog = ref(null)
const tutorialDialog = ref(null)
const addExampleButton = ref(null)
const closeExampleManager = ref(null)
const library = useTemplateLibrary({ api: axios, host: { enabled: isVsCodeMode, post: postHostMessage }, beforeImport: (...args) => props.beforeImport(...args),
  openCase: (...args) => props.openCase(...args), onImported: () => emit('close'),
  pickError: formatCaseRequestError })
const { hiddenBuiltinTemplates, catalogLoading, tplError, tplBusy, gallerySearch, galleryTargetVersion, gallerySourceVersion, galleryFoamFilter, gallerySolverFilter, galleryContext, galleryManager, galleryCopy, guideReferences, tutorialSourceConfig, tutorialInit, knownTutorials, selectedTutorialLabel, matchingPresets, gallerySourceVersions, galleryVersionOptions, galleryFoamOptions, gallerySolverOptions, matchingExamples, loadTemplates, compatibilityForTemplate, versionFilterLabel, openGalleryContext, closeGalleryContextOnOutsidePointer, setGalleryFavorite, removeGalleryTemplate, restoreGalleryTemplate, openGalleryManager, closeGalleryManager, openGalleryCopy, closeGalleryCopy, createGalleryCopy, selectGallerySourceType, addGalleryTemplate, loadTutorialSourceConfig, chooseTutorialSource, useCustomTutorialPath, closeTutorialInitializer, inspectTutorialSource, initializeTutorialCase, tutorialCoverSrc, useTemplate, creation } = library
const collection = ref(ALL_GALLERY_FILTER)
const collections = [
  { id: ALL_GALLERY_FILTER, label: 'project.templateCollectionAll' },
  { id: 'examples', label: 'project.templateCollectionExamples' },
  { id: 'starters', label: 'project.templateCollectionStarters' },
  { id: 'tutorials', label: 'tutorials.collection' },
]
const showExamples = computed(() => [ALL_GALLERY_FILTER, 'examples'].includes(collection.value))
const showStarters = computed(() => collection.value !== 'examples')
const tutorialsOnly = computed(() => collection.value === 'tutorials')
watch(() => galleryManager.value.open, async open => {
  await nextTick()
  if (props.open) (open ? closeExampleManager : addExampleButton).value?.focus()
})
const visiblePresets = computed(() => {
  const query = gallerySearch.value.trim().toLowerCase()
  return matchingPresets.value.filter(item => !tutorialsOnly.value || hasTemplateTutorial(item.key)).map(item => ({
    ...item,
    name: uiText('project.templatePresetName_' + item.key),
    caption: uiText('project.templatePresetCaption_' + item.key),
  })).filter(item => [item.name, item.caption, item.solver, item.application, item.openfoam_version]
    .filter(Boolean).join(' ').toLowerCase().includes(query))
})
const hasFilters = computed(() => Boolean(gallerySearch.value.trim()) || [
  gallerySourceVersion.value, galleryFoamFilter.value, gallerySolverFilter.value,
].some(value => value !== ALL_GALLERY_FILTER))
function resetFilters() {
  gallerySearch.value = ''
  gallerySourceVersion.value = ALL_GALLERY_FILTER
  galleryFoamFilter.value = ALL_GALLERY_FILTER
  gallerySolverFilter.value = ALL_GALLERY_FILTER
}
function close() {
  if (galleryCopy.value.busy || tutorialInit.value.busy || tplBusy.value) return
  if (galleryCopy.value.open) closeGalleryCopy()
  else if (galleryManager.value.open) closeGalleryManager()
  else if (tutorialInit.value.open) closeTutorialInitializer()
  else emit('close')
}
function synchronizeOpen() {
  if (props.open) {
    if (!dialog.value.open) dialog.value.showModal()
    void loadTemplates()
    void loadTutorialSourceConfig()
  } else {
    tutorialDialog.value?.close()
    if (dialog.value.open) dialog.value.close()
  }
}
watch(() => props.open, synchronizeOpen)
onMounted(() => {
  synchronizeOpen()
  window.addEventListener('pointerdown', closeGalleryContextOnOutsidePointer)
  window.addEventListener('prepfoam:gallery-changed', loadTemplates)
})
onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', closeGalleryContextOnOutsidePointer)
  window.removeEventListener('prepfoam:gallery-changed', loadTemplates)
})
</script>

<template>
  <dialog ref="dialog" :aria-label="uiText('project.templates')" class="template-library" @cancel.prevent="close" @click.self="close">
    <section class="library-shell" :inert="galleryCopy.open || galleryManager.open || tutorialInit.open">
      <header class="library-header">
        <h2>{{ uiText('project.templates') }}</h2>
        <a v-if="!isVsCodeMode" :href="`./demos.html?lang=${locale}`" class="demo-link" target="_blank" rel="noopener">{{ uiText('tutorials.demos') }} ↗</a>
        <button type="button" :aria-label="uiText('project.templateClose')" @click="close"><X :size="19" /></button>
      </header>
      <div class="library-controls">
        <div class="catalog-toolbar">
          <div class="catalog-collections" role="group" :aria-label="uiText('project.templateCollection')">
            <button v-for="option in collections" :key="option.id" type="button"
              :aria-pressed="collection === option.id" @click="collection = option.id">
              {{ uiText(option.label) }}
            </button>
          </div>
          <button v-if="showExamples" ref="addExampleButton" type="button" data-testid="add-example-case" class="catalog-add" @click="openGalleryManager">
            <Plus :size="15" aria-hidden="true" />{{ uiText('project.templateAddExample') }}
          </button>
        </div>
        <div class="catalog-toolbar">
          <label class="catalog-search">
            <Search :size="15" aria-hidden="true" />
            <input v-model="gallerySearch" type="search" :aria-label="uiText('project.templateSearch')"
              :placeholder="uiText('project.templateSearch')" />
          </label>
          <button type="button" :disabled="catalogLoading" :aria-label="uiText('project.templateRefresh')" @click="loadTemplates">
            <RefreshCw :size="16" :class="{ 'animate-spin': catalogLoading }" />
          </button>
        </div>
        <div class="catalog-filters" data-testid="example-case-filters">
          <label>
            {{ uiText('project.templateSourceVersion') }}
            <select v-model="gallerySourceVersion">
              <option :value="ALL_GALLERY_FILTER">{{ uiText('project.templateAnyVersion') }}</option>
              <option v-for="version in gallerySourceVersions" :key="version" :value="version">{{ version === 'unknown' ? uiText('project.templateUnknownVersion') : versionFilterLabel(version) }}</option>
            </select>
          </label>
          <label>
            {{ uiText('project.templateDistribution') }}
            <select v-model="galleryFoamFilter">
              <option :value="ALL_GALLERY_FILTER">{{ uiText('project.templateAllDistributions') }}</option>
              <option v-for="foam in galleryFoamOptions" :key="foam" :value="foam">{{ foam }}</option>
            </select>
          </label>
          <label>
            {{ uiText('physics.solver') }}
            <select v-model="gallerySolverFilter">
              <option :value="ALL_GALLERY_FILTER">{{ uiText('project.templateAllSolvers') }}</option>
              <option v-for="solver in gallerySolverOptions" :key="solver" :value="solver">{{ solver }}</option>
            </select>
          </label>
          <label v-if="showExamples">
            {{ uiText('project.templateTargetVersion') }}
            <select v-model="galleryTargetVersion" :title="uiText('project.templateTargetVersionHelp')">
              <option :value="ALL_GALLERY_FILTER">{{ uiText('project.templateAnyVersion') }}</option>
              <option v-for="version in galleryVersionOptions" :key="version" :value="version">{{ version === 'unknown' ? uiText('project.templateUnknownVersion') : versionFilterLabel(version) }}</option>
            </select>
          </label>
        </div>
        <button v-if="hasFilters" type="button" class="catalog-reset" @click="resetFilters">{{ uiText('project.templateResetFilters') }}</button>
        <p v-if="catalogLoading" role="status" class="text-xs text-slate-500">{{ uiText('project.templateLoading') }}</p>
        <p v-if="tplError" role="alert" class="text-xs text-rose-700">{{ tplError }} <button type="button" class="underline" @click="loadTemplates">{{ uiText('project.templateRetry') }}</button></p>

      </div>
      <div class="library-body">
        <section v-if="showExamples" class="catalog-section" aria-labelledby="example-cases-heading">
          <h3 id="example-cases-heading">{{ uiText('project.templateCollectionExamples') }}</h3>
          <p v-if="!catalogLoading && !tplError && !matchingExamples.length" class="text-xs text-slate-500">
            {{ uiText(hasFilters ? 'project.templateNoMatch' : 'project.templateEmptyExamples') }}
          </p>
          <div class="catalog-grid">
              <article
                v-for="t in matchingExamples"
                :key="t.key"
                data-testid="example-case-card"
                :data-case-key="t.key"
                class="group relative overflow-hidden rounded-lg border border-slate-200 bg-white transition-all hover:border-blue-500 hover:shadow-md"
                @contextmenu.prevent="openGalleryContext($event, t)"
              >
                <button
                  type="button"
                  :disabled="!!tplBusy"
                  :aria-label="t.name"
                  :title="galleryDetails(t)"
                  class="flex w-full flex-col text-left disabled:cursor-wait disabled:opacity-50"
                  @click="useTemplate(t)"
                >
                  <div class="relative w-full shrink-0">
                    <CaseThumbnail :src="tutorialCoverSrc(t)" />
                    <Star v-if="t.favorite" :size="14" class="absolute left-2 top-2 fill-amber-400 text-amber-600" :aria-label="uiText('project.templateFavorite')" />
                    <span v-if="compatibilityForTemplate(t).warning"
                          class="absolute right-2 top-2 rounded bg-white/90 p-1 text-amber-700"
                          :title="compatibilityForTemplate(t).detail" role="img" :aria-label="uiText('project.templateVersionConflict')">
                      <AlertTriangle :size="14" aria-hidden="true" />
                    </span>
                    <span v-if="tplBusy === t.key" role="status" class="absolute inset-x-0 bottom-0 bg-white/95 px-2 py-1 text-xs text-blue-700">
                      {{ uiText('project.templateCopying') }}
                    </span>
                  </div>
                  <div class="h-20 w-full min-w-0 border-t border-slate-200 p-2.5">
                    <span data-testid="example-case-title" class="line-clamp-3 break-words text-sm font-medium leading-5 text-slate-900">{{ t.name }}</span>
                  </div>
                </button>
              </article>
          </div>
        </section>
        <section v-if="showStarters" class="catalog-section" aria-labelledby="starter-templates-heading">
          <div class="starter-header">
            <h3 id="starter-templates-heading">{{ tutorialsOnly ? uiText('tutorials.collection') : uiText('project.templateStartCase') }}</h3>
            <a v-if="tutorialsOnly && !isVsCodeMode" href="?practice=pool-fire-2d" target="_blank" rel="noopener">
              {{ uiText('tutorials.poolFirePractice') }} ↗
            </a>
          </div>
          <p v-if="!visiblePresets.length" class="text-xs text-slate-500">{{ uiText('project.templateNoMatch') }}</p>
          <div class="catalog-grid">
            <article v-for="item in visiblePresets" :key="item.key" class="preset-card">
              <button :data-testid="`project-template-${item.key}`" type="button"
                class="preset-main" :title="item.caption" @click="openGalleryCopy({ ...item, preset: item.key })">
                <CaseThumbnail :src="item.cover" />
                <span class="preset-label">
                  <strong>{{ item.name }}</strong>
                  <small v-if="item.importSource">{{ uiText('project.templateImportSourceLabel') }}</small>
                  <small v-else-if="item.application">{{ item.application }}</small>
                  <small v-if="item.attribution">{{ item.attribution }}</small>
                  <small v-if="tutorialsOnly" class="preset-scope">{{ uiText(templateTutorialScope(item.key)) }}</small>
                </span>
              </button>
              <button v-if="hasTemplateTutorial(item.key)" :data-testid="`project-tutorial-${item.key}`" type="button"
                class="preset-tutorial" :aria-label="uiText('tutorials.openNamed', { name: item.name })"
                @click="tutorialDialog.open(item)">
                <BookOpen :size="14" aria-hidden="true" />{{ uiText('tutorials.open') }}
              </button>
            </article>
          </div>
        </section>
      </div>
    </section>
      <div
        v-if="galleryContext"
        data-gallery-context-menu
        data-testid="example-case-context-menu"
        class="fixed z-[90] w-56 rounded border border-slate-300 bg-white p-1 text-xs shadow-xl"
        :style="{ left: `${galleryContext.x}px`, top: `${galleryContext.y}px` }"
        @pointerdown.stop
      >
        <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-2 text-left text-slate-700 hover:bg-slate-100" @click="setGalleryFavorite(galleryContext.template)">
          <Star :size="15" :class="galleryContext.template.favorite ? 'fill-amber-400 text-amber-500' : 'text-slate-500'" />
          {{ uiText(galleryContext.template.favorite ? 'project.templateUnfavorite' : 'project.templateAddFavorite') }}
        </button>
        <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-2 text-left text-rose-700 hover:bg-rose-50" @click="removeGalleryTemplate(galleryContext.template)">
          <Trash2 :size="15" />
          {{ uiText(galleryContext.template.origin === 'user' ? 'project.templateRemoveExample' : 'project.templateHideExample') }}
        </button>
      </div>

    <div v-if="galleryCopy.open" data-testid="example-case-copy-dialog" role="dialog" :aria-label="galleryCopy.preset === 'clone-inputs' ? 'Create Example Case copy' : 'Create Case'"
         class="fixed inset-0 z-[85] grid place-items-center bg-slate-900/35 p-4" @pointerdown.self="closeGalleryCopy">
      <div class="flex max-h-[min(88vh,760px)] w-full max-w-lg flex-col rounded border border-slate-300 bg-white shadow-2xl" @pointerdown.stop>
        <header class="border-b border-slate-200 px-5 py-4">
          <h3 class="text-base font-semibold text-slate-900">{{ galleryCopy.preset === 'clone-inputs' ? 'Create Example Case copy' : 'Create Case' }}</h3>
          <p class="mt-1 text-xs text-slate-600">{{ galleryCopy.template?.name }}</p>
        </header>
        <div class="min-h-0 space-y-3 overflow-y-auto px-5 py-4 text-xs text-slate-600">
          <p>{{ galleryCopy.template?.caption || 'Use this Case as a starting point for independent edits.' }}</p>
          <p>Requires {{ galleryCopy.template?.foam_distribution || 'an OpenFOAM runtime for later mesh and solver execution' }}
             {{ galleryCopy.template?.openfoam_version || '' }} · {{ galleryCopy.template?.solver || 'solver not recorded' }}.</p>
          <div v-if="galleryCopy.template?.learning_goal" class="space-y-2 border-t border-slate-200 pt-3">
            <p><strong class="text-slate-800">Learning goal</strong><br>{{ galleryCopy.template.learning_goal }}</p>
            <p><strong class="text-slate-800">Try with AI</strong><br>{{ galleryCopy.template.ai_prompt }}</p>
            <dl class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
              <dt class="font-medium text-slate-800">Geometry source</dt><dd>{{ galleryCopy.template.geometry_source }}</dd>
              <dt class="font-medium text-slate-800">Mesh method</dt><dd>{{ galleryCopy.template.mesh_method }}</dd>
            </dl>
            <p>{{ galleryCopy.template.editability_scope }}</p>
          </div>
          <p v-if="galleryCopy.preset === 'clone-inputs'"><strong class="text-slate-800">Validation scope</strong><br>{{ galleryCopy.template?.validation_scope || galleryCopy.template?.source_validation_scope || 'Source validation scope has not been indexed; inspect before running.' }}</p>
          <p v-if="galleryCopy.preset === 'clone-inputs'">Copies inputs and any mesh; excludes results and inherited runtime validation.</p>
          <p v-else>Creates an independent Case. Review native preparation, mesh generation and execution separately.</p>
          <section class="border-y border-slate-200 py-3" data-testid="case-creation-references">
            <h4 class="font-semibold text-slate-800">{{ uiMessages.caseGuide.references }}</h4>
            <p v-if="guideReferences.loading" role="status">Loading references…</p>
            <p v-if="guideReferences.error">{{ guideReferences.error }}</p>
            <article v-for="reference in guideReferences.items" :key="reference.id" class="mt-2">
              <a :href="reference.url" target="_blank" rel="noopener noreferrer" class="font-medium text-blue-700 underline">{{ reference.title }} ↗</a>
              <p class="text-[10px] text-slate-500">{{ reference.version }}</p><p>{{ reference.reason }}</p>
            </article>
            <p class="mt-2 text-[11px] text-slate-500">{{ uiMessages.caseGuide.creationNote }}</p>
          </section>
          <label class="block text-slate-700">{{ uiText('project.newCaseName') }}
            <input v-model.trim="galleryCopy.name" :disabled="Boolean(creation.pending.value) || galleryCopy.busy" data-testid="example-case-copy-name" maxlength="64" spellcheck="false"
                   class="mt-1 block h-9 w-full rounded border border-slate-300 px-2 font-mono text-xs" />
          </label>
          <button v-if="creation.pending.value" type="button" :disabled="galleryCopy.busy" class="text-blue-700 underline" @click="createGalleryCopy(true)">{{ uiText('project.checkCreation') }}</button>
          <p v-if="galleryCopy.error" role="alert" class="break-words text-rose-700">{{ galleryCopy.error }}</p>
        </div>
        <div class="flex justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">
          <button type="button" :disabled="galleryCopy.busy" class="rounded border border-slate-300 px-3 py-1.5 text-xs" @click="closeGalleryCopy">{{ uiText('common.cancel') }}</button>
          <button type="button" data-testid="example-case-copy-submit" :disabled="galleryCopy.busy"
                  class="rounded bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-40" @click="createGalleryCopy()">
            {{ galleryCopy.busy ? 'Creating…' : creation.pending.value ? 'Retry same request' : 'Create Case' }}
          </button>
        </div>
      </div>
    </div>

    <div
      v-if="galleryManager.open"
      data-testid="example-case-manager"
      role="dialog" aria-modal="true" aria-labelledby="add-example-heading"
      class="fixed inset-0 z-[85] grid place-items-center bg-slate-900/35 p-4 backdrop-blur-[1px]"
      @pointerdown.self="closeGalleryManager"
    >
      <div class="w-full max-w-xl overflow-hidden rounded-lg border border-slate-300 bg-white shadow-2xl" @pointerdown.stop>
        <div class="flex items-start justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <h3 id="add-example-heading" class="text-base font-semibold text-slate-900">{{ uiText('project.templateAddExampleTitle') }}</h3>
            <p class="mt-1 text-xs text-slate-500">{{ uiText('project.templateAddExampleHint') }}</p>
          </div>
          <button ref="closeExampleManager" type="button" class="grid h-7 w-7 place-items-center rounded text-slate-500 hover:bg-slate-100 hover:text-slate-900" :title="uiText('common.close')" @click="closeGalleryManager">
            <X :size="16" aria-hidden="true" />
            <span class="sr-only">{{ uiText('common.close') }}</span>
          </button>
        </div>

        <div class="space-y-4 px-5 py-4">
          <div class="inline-flex overflow-hidden rounded border border-slate-300">
            <button type="button" class="flex items-center gap-1.5 px-3 py-1.5 text-xs" :class="galleryManager.sourceType === 'case' ? 'bg-slate-800 text-white' : 'bg-white text-slate-600'" @click="selectGallerySourceType('case')">
              <FolderOpen :size="14" /> {{ uiText('project.templateExistingCase') }}
            </button>
            <button type="button" class="flex items-center gap-1.5 border-l border-slate-300 px-3 py-1.5 text-xs" :class="galleryManager.sourceType === 'tutorial' ? 'bg-slate-800 text-white' : 'bg-white text-slate-600'" @click="selectGallerySourceType('tutorial')">
              <BookOpen :size="14" /> {{ uiText('project.templateTutorial') }}
            </button>
          </div>

          <label v-if="galleryManager.sourceType === 'case'" class="block">
            <span class="text-[10px] font-semibold uppercase tracking-widest text-slate-500">Existing Case</span>
            <select v-model="galleryManager.sourcePath" class="mt-1 block h-9 w-full rounded border border-slate-300 bg-white px-2 text-xs text-slate-700">
              <option v-if="!galleryManager.cases.length" value="">No loadable Cases found</option>
              <option v-for="item in galleryManager.cases" :key="item.path" :value="item.path">{{ item.name }} · {{ item.mesh_kind }}</option>
            </select>
          </label>

          <div v-else class="space-y-2">
            <label class="block">
              <span class="text-[10px] font-semibold uppercase tracking-widest text-slate-500">Server Tutorial</span>
              <select v-if="!galleryManager.customTutorial" v-model="galleryManager.sourcePath" class="mt-1 block h-9 w-full rounded border border-slate-300 bg-white px-2 text-xs text-slate-700">
                <option v-for="item in knownTutorials" :key="item.case_path" :value="item.case_path">{{ item.label || item.case_name }} · {{ item.application }}</option>
              </select>
              <input v-else v-model="galleryManager.sourcePath" type="text" spellcheck="false" class="mt-1 block h-9 w-full rounded border border-slate-300 px-2 font-mono text-xs text-slate-700" placeholder="/server/OpenFOAM/tutorials/.../case" />
            </label>
            <button type="button" class="text-[11px] font-medium text-blue-700 hover:text-blue-900" @click="galleryManager.customTutorial = !galleryManager.customTutorial; galleryManager.sourcePath = galleryManager.customTutorial ? '' : knownTutorials[0]?.case_path || ''">
              {{ galleryManager.customTutorial ? 'Choose a known Tutorial' : 'Use a custom server path' }}
            </button>
          </div>

          <label class="block">
            <span class="text-[10px] font-semibold uppercase tracking-widest text-slate-500">Display title <span class="normal-case font-normal">(optional)</span></span>
            <input v-model="galleryManager.title" type="text" maxlength="120" class="mt-1 block h-9 w-full rounded border border-slate-300 px-2 text-xs text-slate-700" placeholder="Use the Case or Tutorial name" />
          </label>

          <div v-if="hiddenBuiltinTemplates.length" class="rounded border border-slate-200 bg-slate-50 px-3 py-2">
            <div class="text-[10px] font-semibold uppercase tracking-widest text-slate-500">Hidden built-in Tutorials</div>
            <div class="mt-1.5 flex flex-wrap gap-1.5">
              <button v-for="key in hiddenBuiltinTemplates" :key="key" type="button" class="rounded border border-slate-300 bg-white px-2 py-1 font-mono text-[10px] text-slate-600 hover:border-blue-400 hover:text-blue-700" @click="restoreGalleryTemplate(key)">
                Restore {{ key }}
              </button>
            </div>
          </div>

          <p v-if="galleryManager.error" class="whitespace-pre-wrap break-all text-xs text-rose-600">{{ galleryManager.error }}</p>
        </div>

        <div class="flex items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">
          <button type="button" :disabled="galleryManager.busy" class="rounded border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-40" @click="closeGalleryManager">{{ uiText('common.cancel') }}</button>
          <button type="button" data-testid="add-example-case-submit" :disabled="galleryManager.busy || !galleryManager.sourcePath.trim()" class="rounded bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-40" @click="addGalleryTemplate">
            {{ uiText(galleryManager.busy ? 'project.templateAdding' : 'project.templateAddSubmit') }}
          </button>
        </div>
      </div>
    </div>

    <div
      v-if="tutorialInit.open"
      data-testid="tutorial-initializer-dialog"
      class="fixed inset-0 z-[80] grid place-items-center bg-slate-900/35 p-4 backdrop-blur-[1px]"
      @pointerdown.self="closeTutorialInitializer"
    >
      <div class="w-full max-w-2xl overflow-hidden rounded-xl border border-slate-300 bg-white shadow-2xl" @pointerdown.stop>
        <div class="flex items-start justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <h3 class="text-base font-semibold text-slate-900">{{ tutorialInit.starter?.name || 'Initialize from Tutorial' }}</h3>
            <p v-if="tutorialInit.starter" class="mt-1 text-xs text-slate-600">{{ uiText('project.templateImportNativeCase') }}</p>
            <p v-else class="mt-1 text-xs text-slate-500">Create an independent, editable Case from server-side OpenFOAM inputs.</p>
          </div>
          <button type="button" aria-label="Close Tutorial initializer" class="rounded px-2 py-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900" @click="closeTutorialInitializer">×</button>
        </div>

        <div class="space-y-4 px-5 py-4">
          <a v-if="tutorialInit.starter" :href="tutorialInit.starter.importSource.referenceUrl" target="_blank" rel="noopener noreferrer"
            class="text-xs text-blue-700 underline">{{ uiText('project.templateBenchmarkReference') }}</a>
          <div v-else class="space-y-1.5">
            <div class="text-[10px] font-semibold uppercase tracking-widest text-slate-500">Known server Tutorials</div>
            <div class="relative">
              <div class="flex overflow-hidden rounded border border-slate-300 bg-white">
                <button type="button" data-testid="selected-server-tutorial" class="min-w-0 flex-1 px-3 py-2 text-left text-xs font-medium text-slate-800 hover:bg-slate-50" @click="tutorialInit.tutorialListOpen = !tutorialInit.tutorialListOpen">
                  {{ selectedTutorialLabel }}
                </button>
                <button type="button" aria-label="Choose server Tutorial" class="w-10 border-l border-slate-300 text-lg leading-none text-slate-500 hover:bg-slate-50 hover:text-indigo-700" @click="tutorialInit.tutorialListOpen = !tutorialInit.tutorialListOpen">…</button>
              </div>
              <div v-if="tutorialInit.tutorialListOpen" data-testid="known-tutorial-panel" class="absolute left-0 right-0 top-full z-20 mt-1 overflow-hidden rounded-lg border border-slate-300 bg-white shadow-xl">
                <button
                  v-for="tpl in knownTutorials"
                  :key="tpl.case_path"
                  type="button"
                  class="flex w-full items-center justify-between gap-3 border-b border-slate-100 px-3 py-2 text-left text-xs hover:bg-indigo-50 last:border-b-0"
                  :class="tutorialInit.sourcePath === tpl.case_path ? 'bg-indigo-50 text-indigo-800' : 'text-slate-700'"
                  @click="chooseTutorialSource(tpl)"
                >
                  <span class="font-medium">{{ tpl.label || tpl.case_name }}</span>
                  <span class="font-mono text-[10px] text-slate-400">{{ tpl.application || 'OpenFOAM' }}</span>
                </button>
                <button type="button" class="w-full border-t border-slate-200 px-3 py-2 text-left text-[11px] text-slate-500 hover:bg-slate-50 hover:text-indigo-700" @click="useCustomTutorialPath">Custom server path…</button>
              </div>
            </div>
          </div>

          <label class="block">
            <span class="text-[10px] font-semibold uppercase tracking-widest text-slate-500">Server Tutorial Case path</span>
            <input
              v-model="tutorialInit.sourcePath"
              data-testid="tutorial-source-path"
              type="text"
              spellcheck="false"
              :readonly="!tutorialInit.customSource"
              class="mt-1 w-full rounded border border-slate-300 px-3 py-2 font-mono text-xs text-slate-700 focus:border-indigo-500 focus:outline-none read-only:bg-slate-50"
              placeholder="/server/OpenFOAM/tutorials/.../case"
              @input="tutorialInit.descriptor = null; tutorialInit.error = ''"
              @change="tutorialInit.customSource && inspectTutorialSource()"
            />
          </label>

          <div v-if="tutorialInit.descriptor" data-testid="tutorial-source-summary" class="grid grid-cols-2 gap-x-4 gap-y-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs sm:grid-cols-4">
            <div><div class="text-[9px] uppercase text-emerald-700">{{ uiText('common.version') }}</div><div class="font-mono text-slate-800">{{ tutorialInit.descriptor.openfoam_version }}</div></div>
            <div><div class="text-[9px] uppercase text-emerald-700">{{ uiText('physics.solver') }}</div><div class="font-mono text-slate-800">{{ tutorialInit.descriptor.application }}</div></div>
            <div><div class="text-[9px] uppercase text-emerald-700">Mesh source</div><div class="text-slate-800">{{ tutorialInit.descriptor.has_blockmesh ? 'blockMesh' : tutorialInit.descriptor.has_snappyhexmesh ? 'snappyHexMesh' : tutorialInit.descriptor.has_polymesh ? 'polyMesh' : 'not detected' }}</div></div>
            <div><div class="text-[9px] uppercase text-emerald-700">Inputs</div><div class="text-slate-800">{{ tutorialInit.descriptor.input_files }} files</div></div>
          </div>
          <div v-if="tutorialInit.descriptor?.runtime_available === false || tutorialInit.descriptor?.version_match === false"
               class="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            {{ uiText(tutorialInit.descriptor.runtime_available === false ? 'tutorials.runtimeMissing' : 'tutorials.runtimeMismatch', { version: tutorialInit.descriptor.runtime_version }) }}
          </div>
          <div v-if="tutorialInit.descriptor?.restart_time" role="status" data-testid="tutorial-restart-warning"
               class="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            {{ uiText('tutorials.restartMissing', { time: tutorialInit.descriptor.restart_time }) }}
          </div>

          <label class="block">
            <span class="text-[10px] font-semibold uppercase tracking-widest text-slate-500">{{ uiText('project.newCaseName') }}</span>
            <div class="mt-1 flex gap-2">
              <input v-model="tutorialInit.caseName" data-testid="tutorial-case-name" type="text" spellcheck="false" class="min-w-0 flex-1 rounded border border-slate-300 px-3 py-2 font-mono text-xs text-slate-800 focus:border-indigo-500 focus:outline-none" />
              <button type="button" aria-label="Choose server destination" class="w-10 rounded border border-slate-300 bg-white text-lg leading-none text-slate-500 hover:border-indigo-400 hover:text-indigo-700" @click.prevent="tutorialInit.destinationPanelOpen = !tutorialInit.destinationPanelOpen">…</button>
            </div>
            <span class="mt-1 block text-[10px] text-slate-500">Destination: <span class="font-mono">{{ tutorialInit.destinationParent || tutorialSourceConfig.cases_root || 'configured PREPFOAM_CASES_ROOT' }}/{{ tutorialInit.caseName || '…' }}</span></span>
          </label>
          <div v-if="tutorialInit.destinationPanelOpen" data-testid="tutorial-destination-panel" class="rounded-lg border border-slate-300 bg-slate-50 p-3">
            <label class="block text-[10px] font-semibold uppercase tracking-widest text-slate-500">Server destination parent</label>
            <input v-model="tutorialInit.destinationParent" data-testid="tutorial-destination-parent" type="text" spellcheck="false" class="mt-1 w-full rounded border border-slate-300 bg-white px-3 py-2 font-mono text-xs text-slate-800 focus:border-indigo-500 focus:outline-none" placeholder="/absolute/server/path" />
            <div v-if="tutorialSourceConfig.destination_roots?.length > 1" class="mt-2 flex flex-wrap gap-1.5">
              <button v-for="root in tutorialSourceConfig.destination_roots" :key="root" type="button" class="rounded border border-slate-300 bg-white px-2 py-1 font-mono text-[10px] text-slate-600 hover:border-indigo-400" @click="tutorialInit.destinationParent = root">{{ root }}</button>
            </div>
          </div>
          <p v-if="tutorialInit.error" class="whitespace-pre-wrap break-all text-xs text-rose-600">{{ tutorialInit.error }}</p>
        </div>

        <div class="flex items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">
          <button type="button" :disabled="!!tutorialInit.busy" class="rounded border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-40" @click="closeTutorialInitializer">{{ uiText('common.cancel') }}</button>
          <button type="button" data-testid="initialize-tutorial-submit" :disabled="!!tutorialInit.busy || !tutorialInit.sourcePath.trim() || !tutorialInit.caseName.trim()" class="rounded bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40" @click="initializeTutorialCase">
            {{ tutorialInit.busy === 'initialize' ? 'Initializing…' : 'Initialize Case' }}
          </button>
        </div>
      </div>
    </div>
    <TemplateTutorial ref="tutorialDialog" />
  </dialog>
</template>

<style scoped>
.template-library { width: min(1060px, 95vw); max-width: none; max-height: 90vh; padding: 0; border: 1px solid #cbd5e1; border-radius: 10px; color: #0f172a; overflow: visible; }
.template-library::backdrop { background: #0f172a66; }
.library-shell { display: flex; flex-direction: column; max-height: 90vh; overflow: hidden; border-radius: inherit; }
.library-header { display: flex; align-items: center; justify-content: space-between; padding: 18px 22px; border-bottom: 1px solid #e2e8f0; background: #f8fafc; }
.library-header h2 { font-size: 18px; font-weight: 650; }
.demo-link { margin: 0 14px 0 auto; color: #036965; font-size: 13px; font-weight: 600; }
.library-header button, .catalog-toolbar > button { padding: 6px; border-radius: 5px; }
.library-controls { padding: 14px 22px 6px; border-bottom: 1px solid #e2e8f0; }
.library-body { min-height: 0; overflow: auto; padding: 0 22px 20px; }
.catalog-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.catalog-collections { display: flex; flex: 1; flex-wrap: wrap; gap: 4px; }
.catalog-collections button, .catalog-toolbar > .catalog-add { border: 1px solid #cbd5e1; border-radius: 5px; padding: 6px 10px; font-size: 12px; font-weight: 600; }
.catalog-collections button[aria-pressed=true] { border-color: #1e40af; background: #1e40af; color: #fff; }
.catalog-toolbar > .catalog-add { display: inline-flex; gap: 6px; align-items: center; color: #1e40af; }
.catalog-add:hover, .catalog-collections button[aria-pressed=false]:hover { background: #eff6ff; }
.catalog-search { display: flex; align-items: center; gap: 8px; flex: 1; min-width: 0; border: 1px solid #cbd5e1; border-radius: 5px; padding: 7px 10px; color: #475569; }
.catalog-search:focus-within { outline: 2px solid #2563eb; outline-offset: 1px; }
.catalog-search input { width: 100%; min-width: 0; outline: none; font-size: 12px; }
.catalog-filters { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-bottom: 8px; }
.catalog-filters label { display: grid; gap: 3px; color: #475569; font-size: 11px; font-weight: 600; }
.catalog-filters select { min-width: 0; width: 100%; height: 32px; border: 1px solid #cbd5e1; border-radius: 5px; padding: 0 8px; background: #fff; color: #334155; font-size: 12px; }
.catalog-reset { color: #1e40af; font-size: 12px; text-decoration: underline; }
.catalog-section { border-top: 1px solid #e2e8f0; padding-top: 12px; margin-top: 16px; }
.starter-header { display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap; column-gap:12px; }
.starter-header a { color:#036965; font-weight:600; font-size:13px; padding:6px 0; margin-bottom:6px; }
.starter-header a:hover { text-decoration:underline; }
.catalog-section h3 { font-size: 14px; font-weight: 650; margin-bottom: 8px; }
.catalog-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(min(100%, 125px), 1fr)); gap: 10px; }
.catalog-grid > * { min-width: 0; max-width: 180px; }
.catalog-grid article:focus-within { outline: 2px solid #2563eb; outline-offset: 2px; }
.preset-card { display: flex; flex-direction: column; overflow: hidden; border: 1px solid #cbd5e1; border-radius: 7px; text-align: left; background: white; }
.preset-card:hover { border-color: #2563eb; }
.preset-main { display: flex; flex: 1; flex-direction: column; text-align: left; }
.preset-main:hover, .preset-tutorial:hover { background: #eff6ff; }
.preset-label { display: block; min-width: 0; width: 100%; padding: 8px 10px; border-top: 1px solid #e2e8f0; overflow-wrap: anywhere; }
.preset-label strong { display: block; font-size: 13px; }
.preset-label small { color: #475569; font-size: 11px; }
.preset-label .preset-scope { display: block; margin-top: 4px; line-height: 1.4; }
.preset-tutorial { display: flex; align-items: center; gap: 6px; border-top: 1px solid #e2e8f0; padding: 7px 10px; color: #1e40af; font-size: 12px; font-weight: 600; text-align: left; }
.preset-tutorial svg { flex: none; }
button:focus-visible, select:focus-visible { outline: 2px solid #2563eb; outline-offset: 2px; }
@media(max-width:650px) {
  .library-header, .library-controls { padding: 10px 12px; }
  .library-body { padding: 0 12px 12px; }
  .catalog-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .catalog-collections { flex-basis: 100%; }
}
</style>
