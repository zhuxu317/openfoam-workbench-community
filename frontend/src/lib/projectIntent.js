// Only explicit unit-bearing literals produce candidates. Never infer topology from a sketch.
export const maximums=['aluminium · max(T)','aluminium/heat_source · max(T)']
export const ventolaId='electronics-cooling-ventola'
export const rotorId='simple-rotor-tutorial'
export const channelId='channel-teaching'
const topics=[
  [channelId,/教学通道|通道流|通道内流|直流道|矩形流道|\b(?:channel[ -]flow|rectangular[ -]channel)\b/i],
  [ventolaId,/散热器|散热片|铝翅片|\b(?:ventola|heat[ -]?sink)\b/i],
  [rotorId,/搅拌|转子|叶轮|\b(?:impeller|rotor|stirred tank)\b/i],
  ['backward-step-teaching',/后向台阶|后台阶|backward[ -](?:facing[ -])?step/i],
  ['car-aero-tutorial',/汽车|车身|轿车|车辆|\b(?:car|automotive|vehicle)\b/i],
  ['fm-cartons-tutorial',/火灾|着火|燃烧|\b(?:fire|flame|firefoam)\b/i]
]
export function suggestLesson(brief) {
  const matches=topics.filter(([,pattern])=>pattern.test(brief))
  if(matches.length!==1||/Rotor[\s-]*37|Francis[\s-]*99/i.test(brief))return null
  return matches[0][0]
}
export function temperatureScope(text){
  const solid=/(?:铝件|铝体|alumini?um)(?:的|\s*)?(?:最高温度|峰值温度|maximum|peak)/i.test(text)
  const patch=/(?:加热面|热源面|heated surface|heated patch)(?:的|\s*)?(?:最高温度|峰值温度|maximum|peak)/i.test(text)
  if(solid!==patch)return solid?0:1
  const a=/铝件|铝体|alumini?um/i.test(text),b=/加热面|热源面|heat(?:ed)?[- ](?:source|surface)/i.test(text)
  if(a!==b)return a?0:1
}

export function scopeMismatch(design){
  const scope=temperatureScope(design.brief||'')
  const goal=maximumGoal(design)
  return design.model==='cooling'&&goal&&scope!=null&&maximums[scope]!==goal.name?scope:null
}

export function candidates(brief,model,base={}) {
  let text=brief.replaceAll('−','-').replaceAll('℃','°C').replace(/摄氏度/g,'°C')
    .replace(/(\d)\s*瓦(?!特每|[\/每])/g,'$1 W').replace(/米每秒|米\/秒/g,'m/s').replace(/转\/分(?:钟)?|转每分钟/g,'rpm')
  const result={},ambiguous=[]
  function one(key,pattern,convert=n=>n){
    const matches=[...text.matchAll(pattern)]
    const numbers=[...new Set(matches.map(m=>Number(m[1])))]
    const range=matches.some(m=>
      /\d\s*(?:[~～—–\-/、]|至|到|或|to\b|or\b|and\b)\s*$/i.test(text.slice(0,m.index))
      || /^\s*(?:[~～—–\-]|至|到|to\b)\s*[+-]?\d/i.test(text.slice(m.index+m[0].length)))
    if(numbers.length>1||range)ambiguous.push(key)
    else if(numbers.length===1&&Number.isFinite(numbers[0]))result[key]=convert(numbers[0])
  }
  if(['cooling','car_aero','backward_step'].includes(model))
    one('inlet_speed_m_s',/(?<![\d.eE+-])([+-]?\d+(?:\.\d+)?)\s*m\s*\/\s*s(?![\w²])/gi)
  if(model==='channel'){
    one('flow_m3_s',/(?<![\d.eE+-])([+-]?\d+(?:\.\d+)?)\s*L\s*\/\s*min(?!\w)/gi,n=>Number((n/60000).toPrecision(14)))
    const area=base.width_m*base.height_m
    if(Number.isFinite(area)&&area>0){
      one('inlet_speed_m_s',/(?<![\d.eE+-])([+-]?\d+(?:\.\d+)?)\s*m\s*\/\s*s(?![\w²])/gi)
      const speed=result.inlet_speed_m_s
      if(speed!=null){
        const flow=Number((speed*area).toPrecision(14))
        if(result.flow_m3_s!=null&&Math.abs(result.flow_m3_s-flow)>1e-12)ambiguous.push('flow_m3_s')
        result.flow_m3_s=flow
      }
      delete result.inlet_speed_m_s
      if(ambiguous.length)delete result.flow_m3_s
    }
  }
  if(model==='car_aero'){
    one('body_length_m',/(?:车身长(?:度)?|车长|body length|car length)\s*(?:为|改为|设为|is|to|=|:|：)?\s*(\d+(?:\.\d+)?)\s*(?:m(?![\w/])|米)/gi)
    one('cabin_height_m',/(?:座舱高(?:度)?|车舱高(?:度)?|cabin height)\s*(?:为|改为|设为|is|to|=|:|：)?\s*(\d+(?:\.\d+)?)\s*(?:m(?![\w/])|米)/gi)
  }
  if(model==='fire')one('ambient_c',/(?:环境温度|ambient temperature)\s*(?:为|改为|设为|is|to|=|:|：)?\s*([+-]?\d+(?:\.\d+)?)\s*°\s*C/gi)
  if(model==='cooling'){
    const transition=/从\s*(\d+(?:\.\d+)?)\s*W\s*(?:改为|调整为|更改为|调至|改成)\s*(?=\d+(?:\.\d+)?\s*W(?!\w|\s*[/·]))/gi
    const from=[...text.matchAll(transition)]
    if(from.length===1 && (base.heat_source_power_w==null||base.heat_source_power_w===Number(from[0][1])))
      text=text.replace(transition,' ')
    one('heat_source_power_w',/(?<![\d.eE+-])([+-]?\d+(?:\.\d+)?)\s*W(?!\w|\s*[/·])/gi)
    one('threshold',/(?:低于|小于|上限(?:设为|改为|为)|below|under|<)\s*([+-]?\d+(?:\.\d+)?)\s*°\s*C/gi)
    one('inlet_temperature_k',/(?:进风|入口|inlet)(?:\s*(?:温度|空气温度|temperature|air temperature))?\s*(?:设为|改为|为|取|=|at|of|is|to|:|：)?\s*([+-]?\d+(?:\.\d+)?)\s*°\s*C/gi,n=>+(n+273.15).toFixed(9))
    const scope=temperatureScope(text)
    if(scope!=null&&Number.isFinite(result.threshold))result.target=scope
  }
  if(model==='mixer'){
    one('omega_rad_s',/(?<![\d.eE+-])([+-]?\d+(?:\.\d+)?)\s*rpm\b/gi,n=>n*Math.PI/30)
    // A request to reverse can be relative to a prior case. Clockwise depends on the viewing axis.
    if(/反转|反向|顺时针|逆时针|\b(?:revers(?:e|ed|ing)|(?:counter[- ]?|anti[- ]?)?clockwise|ccw|cw)\b/i.test(text)
        && !/[+-]\d+(?:\.\d+)?\s*rpm\b/i.test(text) && !ambiguous.length){
      const speed=Math.abs(result.omega_rad_s)
      return {result:{},ambiguous:['omega_rad_s'],directionMagnitude:speed||null}
    }
  }
  return {result,ambiguous}
}

export function maximumGoal(design){
  return design.goals?.find(g=>maximums.includes(g.name)&&g.unit==='°C'&&g.mode==='lt'&&!g.source)
}
export function setMaximum(design,target,limit){
  if(!design.goals)design.goals=[]
  const next={name:maximums[target],mode:'lt',limit,source:null,unit:'°C'}
  const old=maximumGoal(design)
  if(old)Object.assign(old,next)
  else design.goals.push(next)
}
