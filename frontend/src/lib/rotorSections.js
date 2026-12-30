// Seven public sections from scripts/rotor37/profiles.py in millimetres.
// Use gallery coordinates as data only. The standalone gallery file is not a module.
export function readSections(source){
  const data=/\bconst sections\s*=\s*(\[.*\])\s*;?\s*$/s.exec(source)
  if(!data)throw Error('Missing section data')
  const sections=JSON.parse(data[1])
  if(!Array.isArray(sections)||sections.length!==7||!sections.every((s,i)=>
    Array.isArray(s)&&s.length===(i===6?46:44)&&s.every(p=>
      Array.isArray(p)&&p.length===3&&p.every(v=>Number.isFinite(v)&&Math.abs(v)<300)&&p[1]>100)))
    throw Error('Unexpected section layout')
  return sections
}

export const bladeView=()=>({station:.9,zoom:10,yaw:-8,tilt:17})
const radius=p=>Math.hypot(p[1],p[2])
const arc=p=>Math.atan2(p[2],p[1])*radius(p)
const lerp=(a,b,t)=>a+(b-a)*t
const taper=t=>Math.abs(t)>=1?0:Math.cos(Math.PI/2*t)**2

// Interpolate both sides onto common chordwise stations while retaining the original edges.
function uniform(section){
  const last=section.length/2
  return Array.from({length:88},(_,i)=>{
    const u=i*last/44, index=Math.floor(u)
    return section[index].map((v,j)=>lerp(v,section[(index+1)%section.length][j],u-index))
  })
}
export function bladeStack(sections){
  const root=radius(sections[0][0]),height=radius(sections.at(-1)[0])-root
  const rows=sections.map(s=>({span:(radius(s[0])-root)/height,points:uniform(s)}))
  for(const span of [.5,.9]){
    const i=rows.findIndex(s=>s.span>span),a=rows[i-1],b=rows[i]
    const t=(span-a.span)/(b.span-a.span)
    const points=a.points.map((p,index)=>{
      const q=b.points[index],r=lerp(radius(p),radius(q),t),theta=lerp(arc(p),arc(q),t)/r
      return [lerp(p[0],q[0],t),r*Math.cos(theta),r*Math.sin(theta)]
    })
    rows.splice(i,0,{span,points})
  }
  return rows
}

export function adjustedStack(stack,offsets){
  const [angle,aft,mid,tip]=offsets
  let max=0
  const rows=stack.map(({span,points})=>{
    const first=points[0],last=points[points.length/2]
    const dx=last[0]-first[0],dy=arc(last)-arc(first)
    const outer=taper((span-.9)/.36),inner=taper((span-.5)/.4)
    const sweep=tip/100*dx*taper((1-span)/.4)
    // Shift paired points along the section normal. The root stays fixed.
    const shifted=points.map((p,i)=>{
      const q=points[(points.length-i)%points.length]
      const x=(p[0]+q[0])/2-first[0],y=(arc(p)+arc(q))/2-arc(first)
      const u=Math.max(0,Math.min(1,(x*dx+y*dy)/(dx*dx+dy*dy)))
      const delta=outer*(Math.tan(angle*Math.PI/180)*u*(1-u)**3+aft/100*taper((u-.7)/.29))+
        inner*mid/100*taper((u-.5)/.48)
      if(delta===0&&sweep===0)return p
      const r=radius(p),theta=(arc(p)+delta*dx)/r
      const next=[p[0]+sweep-delta*dy,r*Math.cos(theta),r*Math.sin(theta)]
      max=Math.max(max,Math.hypot(...p.map((v,j)=>next[j]-v)))
      return next
    })
    return {span,points:shifted}
  })
  return {rows,max}
}

export function developedSection(reference,design,zoom=1){
  const first=reference[0],last=reference[reference.length/2]
  const dx=last[0]-first[0],dy=arc(last)-arc(first)
  const chord=Math.hypot(dx,dy)
  return design.map((p,i)=>{
    const x=lerp(reference[i][0],p[0],zoom)-first[0]
    const y=lerp(arc(reference[i]),arc(p),zoom)-arc(first)
    return [(x*dx+y*dy)/chord,(y*dx-x*dy)/chord]
  })
}
