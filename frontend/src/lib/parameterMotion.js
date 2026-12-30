import {ref,computed,watch,onBeforeUnmount} from 'vue'
import {different} from './rotorDesign.js'

// The session commits one undo step. Only rendered positions interpolate between steps.
export function useParameterMotion(trial,axes,locked){
  const state=trial.state,animated=ref(null)
  const values=computed(()=>animated.value||state.values)
  const running=computed(()=>!!state.cursor||state.queued.length>0&&!state.paused)
  let raf
  function stop(){
    cancelAnimationFrame(raf)
    animated.value=null
  }
  watch(()=>state.cursor,c=>{
    stop()
    if(!c||matchMedia('(prefers-reduced-motion: reduce)').matches)return
    const start=performance.now()
    function step(t){
      const x=Math.min(1,Math.max(0,(t-start-160)/825))
      if(x===1){animated.value=null;return}
      const v=[...state.values],a=axes()[c.i]
      if(!a)return
      const n=c.from+(c.value-c.from)*x*x*(3-2*x)
      v[c.i]=a.role?Number(n.toPrecision(4)):Number((Math.round(n/a.step)*a.step).toFixed(2))
      if(!animated.value||different(animated.value,v))animated.value=v
      raf=requestAnimationFrame(step)
    }
    step(start)
  },{immediate:true})
  onBeforeUnmount(stop)
  function takeover(){
    if(locked())return
    const v=animated.value,i=state.active
    trial.pause()
    if(v&&v[i]!==state.values[i]){trial.move(i,v[i]);trial.end()}
  }
  function undo(e){
    if(!(e.metaKey||e.ctrlKey)||e.key.toLowerCase()!=='z'||locked())return
    e.preventDefault()
    trial.undo(e.shiftKey)
  }
  return {animated,values,running,stop,takeover,undo}
}
