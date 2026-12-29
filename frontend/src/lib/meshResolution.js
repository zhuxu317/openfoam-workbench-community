export function cellCount(kind, cells) {
  if (!Array.isArray(cells) || cells.length!==(kind==='step'?6:3) ||
      cells.some(n=>!Number.isInteger(n)||n<1)) return null
  const [a,b,c,d,upper,lower]=cells
  return kind==='step' ? (a+b+c+d)*upper+(c+d)*lower : a*b*c
}

export function meshLevels(kind, base, maxCells, sampled) {
  if(!cellCount(kind,base)) return []
  const cad=kind==='cad'
  const min=cad?4:1, max=cad?80:kind==='native'?Number.MAX_SAFE_INTEGER:200
  const cap=kind==='native'?Number.MAX_SAFE_INTEGER:kind==='box'?200000:100000
  const seen=new Set()
  return [1,.75,.5,1.25,1.5].map(scale=>{
    // Keep a single layer intact and never change the CAD refinement settings.
    const cells=base.map(n=>n===1&&!cad ? 1 : Math.max(min,Math.round(n*scale)))
    const count=cellCount(kind,cells)
    const reason=cells.some(n=>n>max) || count>cap || (cad && !(count<maxCells)) ? 'limit'
      : sampled && cells[1]*cells[2]>1024 ? 'inlet' : seen.has(cells.join())?'duplicate':''
    seen.add(cells.join())
    return {scale,cells,count,reason}
  }).sort((a,b)=>a.scale-b.scale)
}
