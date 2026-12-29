import { reactive, ref } from 'vue'

/**
 * Owns monitor editing and monitor-service actions for the Properties panel.
 *
 * Monitor definitions are kept as workflow data; transient request state and
 * form drafts stay inside this controller so Properties only wires the view.
 */
export function useMonitorController({ workflow, emit, axios, pickError }) {
  const newXs = reactive({ name: '', origin: [0, 0, 0], normal: [0, 1, 0], fields: 'T U' })
  const newPm = reactive({ name: '', patch: '', operation: 'average', fields: 'T' })
  const newVm = reactive({
    name: '', operation: 'volIntegrate', fields: 'Qdot',
    region_type: 'all', region_name: '', box_min: [-1, -1, 0], box_max: [1, 1, 2],
    weight_field: '', write_interval: 1,
  })
  const newCm = reactive({ name: 'water_inventory', cloud: 'reactingCloud1', write_interval: 1 })
  const newDerived = reactive({ name: 'O2_dry', expression: 'O2/(1-H2O)', dimensions: '[0 0 0 0 0 0 0]' })
  const newProbe = reactive({ name: '', position: [0, 0, 0], fields: 'T U' })
  const newIso = reactive({ name: '', iso_field: 'T', iso_value: 600, fields: 'T U' })
  const monitorsApplying = ref(false)
  const monitorsMessage = ref('')
  const monitorResults = ref(null)
  const monitorCollecting = ref(false)
  const probeValidation = ref(null)
  const probeValidationBusy = ref(false)

  function _ensureMonitors() {
    if (!workflow.monitors) {
      emit('update', {
        monitors: {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], derived_fields: [], probes: [], iso_surfaces: [],
        },
      })
    }
  }

  function _patchMonitors(patch) {
    const ms = workflow.monitors || {
      cross_sections: [], patch_monitors: [], volume_monitors: [],
      cloud_monitors: [], derived_fields: [], probes: [], iso_surfaces: [],
    }
    const next = {
      cross_sections: [...(ms.cross_sections || [])],
      patch_monitors: [...(ms.patch_monitors || [])],
      volume_monitors: [...(ms.volume_monitors || [])],
      cloud_monitors: [...(ms.cloud_monitors || [])],
      derived_fields: [...(ms.derived_fields || [])],
      probes: [...(ms.probes || [])],
      iso_surfaces: [...(ms.iso_surfaces || [])],
      ...patch,
    }
    emit('update', { monitors: next })
  }

  function addIso() {
    if (!newIso.name) return
    _ensureMonitors()
    const ms = workflow.monitors || { iso_surfaces: [] }
    _patchMonitors({
      iso_surfaces: [
        ...(ms.iso_surfaces || []),
        {
          name: newIso.name, iso_field: newIso.iso_field, iso_value: Number(newIso.iso_value),
          fields: newIso.fields.split(/\s+/).filter(Boolean),
        },
      ],
    })
    newIso.name = ''
  }
  function removeIso(i) {
    const ms = workflow.monitors
    _patchMonitors({ iso_surfaces: ms.iso_surfaces.filter((_, idx) => idx !== i) })
  }

  function addXs() {
    if (!newXs.name) return
    _ensureMonitors()
    const ms = workflow.monitors || { cross_sections: [] }
    _patchMonitors({
      cross_sections: [
        ...(ms.cross_sections || []),
        {
          name: newXs.name,
          origin: [...newXs.origin],
          normal: [...newXs.normal],
          fields: newXs.fields.split(/\s+/).filter(Boolean),
        },
      ],
    })
    newXs.name = ''
  }
  function removeXs(i) {
    const ms = workflow.monitors
    _patchMonitors({ cross_sections: ms.cross_sections.filter((_, idx) => idx !== i) })
  }

  function addPm() {
    if (!newPm.name || !newPm.patch) return
    _ensureMonitors()
    const ms = workflow.monitors || { patch_monitors: [] }
    _patchMonitors({
      patch_monitors: [
        ...(ms.patch_monitors || []),
        {
          name: newPm.name, patch: newPm.patch, operation: newPm.operation,
          fields: newPm.fields.split(/\s+/).filter(Boolean), write_interval: 1,
        },
      ],
    })
    newPm.name = ''
  }
  function removePm(i) {
    const ms = workflow.monitors
    _patchMonitors({ patch_monitors: ms.patch_monitors.filter((_, idx) => idx !== i) })
  }

  function addVm() {
    if (!newVm.name || !newVm.fields.trim()) return
    if (newVm.region_type === 'cellZone' && !newVm.region_name.trim()) return
    if (newVm.region_type === 'box' && newVm.box_min.some((value, index) => Number(value) >= Number(newVm.box_max[index]))) return
    if (newVm.operation === 'weightedVolIntegrate' && !newVm.weight_field.trim()) return
    const ms = workflow.monitors || { volume_monitors: [] }
    _patchMonitors({
      volume_monitors: [
        ...(ms.volume_monitors || []),
        {
          name: newVm.name,
          operation: newVm.operation,
          fields: newVm.fields.split(/\s+/).filter(Boolean),
          region_type: newVm.region_type,
          region_name: newVm.region_type === 'cellZone' ? newVm.region_name : '',
          box_min: newVm.region_type === 'box' ? [...newVm.box_min] : null,
          box_max: newVm.region_type === 'box' ? [...newVm.box_max] : null,
          weight_field: newVm.operation === 'weightedVolIntegrate' ? newVm.weight_field.trim() : '',
          write_interval: Math.max(1, Number(newVm.write_interval) || 1),
        },
      ],
    })
    newVm.name = ''
  }
  function removeVm(i) {
    const ms = workflow.monitors
    _patchMonitors({ volume_monitors: ms.volume_monitors.filter((_, idx) => idx !== i) })
  }

  function addDerivedField() {
    if (!newDerived.name || !newDerived.expression.trim()) return
    const ms = workflow.monitors || { derived_fields: [] }
    _patchMonitors({
      derived_fields: [
        ...(ms.derived_fields || []),
        { ...newDerived },
      ],
    })
    newDerived.name = ''
    newDerived.expression = ''
  }

  function removeDerivedField(i) {
    const ms = workflow.monitors
    _patchMonitors({ derived_fields: (ms.derived_fields || []).filter((_, idx) => idx !== i) })
  }

  function addCm() {
    if (!newCm.name || !newCm.cloud) return
    const ms = workflow.monitors || { cloud_monitors: [] }
    _patchMonitors({
      cloud_monitors: [
        ...(ms.cloud_monitors || []),
        {
          name: newCm.name, cloud: newCm.cloud,
          write_interval: Math.max(1, Number(newCm.write_interval) || 1),
        },
      ],
    })
    newCm.name = ''
  }
  function removeCm(i) {
    const ms = workflow.monitors
    _patchMonitors({ cloud_monitors: ms.cloud_monitors.filter((_, idx) => idx !== i) })
  }

  function addProbe() {
    if (!newProbe.name) return
    _ensureMonitors()
    const ms = workflow.monitors || { probes: [] }
    _patchMonitors({
      probes: [
        ...(ms.probes || []),
        {
          name: newProbe.name, position: [...newProbe.position],
          fields: newProbe.fields.split(/\s+/).filter(Boolean),
        },
      ],
    })
    probeValidation.value = null
    newProbe.name = ''
  }
  function removeProbe(i) {
    const ms = workflow.monitors
    _patchMonitors({ probes: ms.probes.filter((_, idx) => idx !== i) })
    probeValidation.value = null
  }

  async function validateProbeLocations() {
    const casePath = workflow.geometry?.case_path
    const probes = workflow.monitors?.probes || []
    if (!casePath || !probes.length) return
    probeValidationBusy.value = true
    monitorsMessage.value = ''
    try {
      const { data } = await axios.post('/api/monitor/probes/validate', {
        case_path: casePath,
        probes,
        include_nearest_cell: true,
      }, { timeout: 600_000 })
      probeValidation.value = data
      monitorsMessage.value = data.all_valid
        ? `All ${data.valid_count} probe(s) map to fluid cells.`
        : `${data.invalid_count} probe(s) lie outside the fluid mesh; review the suggested cell centres.`
    } catch (error) {
      monitorsMessage.value = `probe validation failed: ${pickError(error)}`
    } finally {
      probeValidationBusy.value = false
    }
  }

  function snapProbeToSuggestedCell(index) {
    const suggestion = probeValidation.value?.probes?.[index]?.nearest_cell?.position
    if (!suggestion) return
    const probes = (workflow.monitors?.probes || []).map((probe, probeIndex) => (
      probeIndex === index ? { ...probe, position: [...suggestion] } : probe
    ))
    _patchMonitors({ probes })
    probeValidation.value = null
    monitorsMessage.value = 'Probe moved to the suggested fluid-cell centre; validate again before applying.'
  }

  async function applyMonitorsToCase() {
    if (!workflow.geometry) return
    monitorsApplying.value = true
    monitorsMessage.value = ''
    try {
      const res = await axios.post('/api/monitor/apply', {
        case_path: workflow.geometry.case_path,
        monitors: workflow.monitors || { cross_sections: [], patch_monitors: [], probes: [] },
      })
      monitorsMessage.value = `Applied: ${res.data.n_cross_sections} xs · ${res.data.n_patch_monitors} patch · ${res.data.n_volume_monitors} volume · ${res.data.n_cloud_monitors} cloud · ${res.data.n_probes} probes`
    } catch (e) {
      monitorsMessage.value = `error: ${pickError(e)}`
    } finally {
      monitorsApplying.value = false
    }
  }

  async function collectMonitorResults() {
    if (!workflow.geometry?.case_path) return
    monitorCollecting.value = true
    monitorsMessage.value = ''
    try {
      const { data } = await axios.post('/api/monitor/collect', {
        case_path: workflow.geometry.case_path,
      }, { timeout: 120_000 })
      monitorResults.value = data
      monitorsMessage.value = `Collected ${data.datasets?.length || 0} numeric monitor dataset(s).`
    } catch (e) {
      monitorsMessage.value = `collect failed: ${pickError(e)}`
    } finally {
      monitorCollecting.value = false
    }
  }

  function downloadMonitorResults() {
    const casePath = workflow.geometry?.case_path
    if (!casePath) return
    window.open(`/api/monitor/export?case_path=${encodeURIComponent(casePath)}`, '_blank')
  }

  return {
    newXs,
    newPm,
    newVm,
    newCm,
    newDerived,
    newProbe,
    newIso,
    monitorsApplying,
    monitorsMessage,
    monitorResults,
    monitorCollecting,
    probeValidation,
    probeValidationBusy,
    addIso,
    removeIso,
    addXs,
    removeXs,
    addPm,
    removePm,
    addVm,
    removeVm,
    addDerivedField,
    removeDerivedField,
    addCm,
    removeCm,
    addProbe,
    removeProbe,
    validateProbeLocations,
    snapProbeToSuggestedCell,
    applyMonitorsToCase,
    collectMonitorResults,
    downloadMonitorResults,
  }
}
