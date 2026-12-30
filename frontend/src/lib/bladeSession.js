import {reactive} from 'vue'
import {bladeAxes, different, validOffset} from './rotorDesign.js'

export function bladeSession(){
  return parameterSession(()=>bladeAxes,validOffset)
}

export function parameterSession(axes,acceptable){
  const valid=(i,v)=>!!axes()[i]&&acceptable(v,axes()[i])
  const validValues=v=>Array.isArray(v)&&v.length===axes().length&&v.every((n,i)=>valid(i,n))
  const state=reactive({
    values:axes().map(()=>0),locks:[],paused:false,undo:[],redo:[],cursor:null,
    active:0,source:'',queued:[],serial:0
  })
  let drag=null, timer
  const snapshot=()=>({values:[...state.values],locks:[...state.locks]})
  function push(before){
    state.undo=[...state.undo.slice(-39),before]
    state.redo=[]
  }
  function suspend(){
    clearTimeout(timer)
    state.cursor=null
  }
  function pause(at){
    const c=state.cursor
    if(c&&validValues(at)&&at[c.i]!==c.value){
      if(!state.queued.some(entry=>entry.i===c.i))state.queued.unshift(c)
      state.values[c.i]=at[c.i]
    }
    suspend()
    state.paused=true
  }
  function end(){
    if(drag&&different(drag.values,state.values))push(drag)
    drag=null
  }
  function reset(values){
    suspend()
    drag=null
    Object.assign(state,{values:[...values],undo:[],redo:[],locks:[],paused:false,source:'',queued:[],active:0})
  }
  function restore(saved,baseline){
    reset(baseline)
    if(!saved||!validValues(saved.values)||!Array.isArray(saved.locks))return
    state.values=[...saved.values]
    state.locks=axes().map((_,i)=>i).filter(i=>saved.locks.includes(i))
    state.paused=true
    if(different(saved.values,baseline))push({values:[...baseline],locks:[]})
  }
  function move(i,value){
    if(!valid(i,value))return
    pause()
    drag??=snapshot()
    state.source='user'
    state.active=i
    if(!state.locks.includes(i))state.locks.push(i)
    state.values[i]=value
  }
  function recall(values){
    if(!validValues(values)||!different(values,state.values))return
    end()
    pause()
    push(snapshot())
    state.active=values.findIndex((v,i)=>v!==state.values[i])
    state.values=[...values]
    state.source='user'
    state.locks=axes().map((_,i)=>i)
  }
  function undo(redo=false){
    end()
    const from=redo?state.redo:state.undo, to=redo?state.undo:state.redo
    if(!from.length)return
    pause()
    to.push(snapshot())
    const prev=from.pop()
    state.active=Math.max(0,prev.values.findIndex((v,i)=>v!==state.values[i]))
    Object.assign(state,prev,{source:'user'})
  }
  function advance(){
    if(state.paused||state.cursor)return
    while(state.queued.length){
      const {i,value,source}=state.queued.shift()
      if(state.locks.includes(i)||state.values[i]===value)continue
      end()
      push(snapshot())
      state.active=i
      state.source=source
      state.cursor={i,from:state.values[i],value,source,serial:++state.serial}
      state.values[i]=value
      timer=setTimeout(()=>{state.cursor=null;advance()},1450)
      return
    }
  }
  function queue(i,value,source='codex'){
    if(!valid(i,value))return
    state.queued=state.queued.filter(x=>x.i!==i)
    state.queued.push({i,value,source})
    advance()
  }
  function resume(){
    end()
    state.paused=false
    advance()
  }
  function stage(values){
    if(!validValues(values)){pause();state.queued=[];return}
    state.queued=[]
    values.forEach((v,i)=>queue(i,v))
  }
  function discard(){
    suspend()
    state.queued=[]
  }
  return {state,move,recall,end,pause,resume,queue,stage,undo,reset,restore,snapshot,discard}
}
