<script setup>
import { computed } from 'vue'
import {
  Activity, ArrowLeftRight, BookOpen, Box, Boxes, ChartColumn, ClipboardCheck, Cpu, Download,
  FileText, Flame, FolderOpen, Grid3X3, Layers3, ListChecks, LogIn, LogOut, MapPin, Monitor,
  Move3d, PanelsTopLeft, Pencil, Play, Ruler, Server, Settings2, SlidersHorizontal, Square,
  TableProperties, Thermometer, Wind,
} from '@lucide/vue'

const props = defineProps({ name:String })
const symbols = [
  [/inlet|inflow/, LogIn], [/outlet|outflow/, LogOut], [/interface|_to_|coupled|cyclic/, ArrowLeftRight],
  [/overview/, PanelsTopLeft], [/quality|validation/, ClipboardCheck], [/topology|boundary/, Square],
  [/control|params|method/, SlidersHorizontal], [/wall|mesh|grid/, Grid3X3], [/heat|fire|ignit/, Flame], [/temperature|thermal/, Thermometer],
  [/fluid|^air$|velocity/, Wind], [/solid|aluminium|body/, Box], [/patch|face/, Square],
  [/source|files|folder/, FolderOpen], [/knowledge|documentation/, BookOpen], [/runtime|host|server/, Server],
  [/compute|solver/, Cpu], [/workbench|display|scene/, Monitor], [/location|sampl|probe/, MapPin],
  [/quantit|dimensions|length/, Ruler], [/transform|position/, Move3d], [/geomet|component/, Boxes],
  [/convergence|residual|monitor/, Activity], [/result|plot|chart/, ChartColumn], [/export/, Download],
  [/numerics|parameter|control|setting/, SlidersHorizontal], [/operations|physics/, Settings2],
  [/region|layer|material/, Layers3], [/capabilities|check/, ClipboardCheck],
  [/log|history|document/, FileText], [/run|execute/, Play], [/annotate/, Pencil], [/field|values/, TableProperties],
]
const icon = computed(() => symbols.find(([test]) => test.test((props.name || '').toLowerCase()))?.[1] || ListChecks)
</script>
<template><component :is="icon" class="workspace-icon" :size="14" :stroke-width="1.7" aria-hidden="true" /></template>
