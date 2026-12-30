const entities={'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>entities[c])
const styles=`
*{box-sizing:border-box}
body{margin:0;background:#f4f7fb;color:#1a3049;font:15px/1.55 system-ui,-apple-system,'Microsoft YaHei',sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:960px;margin:auto;padding:34px clamp(16px,4vw,48px);background:white;border-top:5px solid #2459ac}
h1,h2,p,figure,dl,dd{margin:0}
h1{font-size:clamp(24px,4vw,32px);font-weight:650}
h2{font-size:17px;margin:24px 0 10px}
header{border-bottom:1px solid #dae4ef;padding-bottom:14px}
header p:first-child{color:#235aab;font-size:14px;font-weight:600}
header p:last-child,dt,figcaption,.muted,footer{color:#49617c}
.note{padding:10px 14px;background:#fff6e5;border-left:3px solid #b96716;color:#744012;margin:16px 0}
dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,235px),1fr));gap:7px}
dl div{background:#f1f5f9;padding:12px;border-radius:4px}
dt,.muted,figcaption,footer{font-size:13px}
dd{font-weight:600}
.primary{background:#eaf2ff;color:#124795}
.primary dd{font-size:18px}
img{display:block;width:100%;max-height:460px;object-fit:contain}
svg{display:block;width:100%;height:auto}
figure{margin-top:14px}
table{border-collapse:collapse;width:100%;font-size:14px;margin:10px 0}
td,th{padding:5px 8px;border-bottom:1px solid #dde5ef;text-align:right}
th{background:#f1f5f9;color:#263f5b}
th:first-child,td:first-child{text-align:left}
summary{cursor:pointer;color:#2459ac;font-weight:600;margin:12px 0}
footer{padding-top:18px;border-top:1px solid #dae4ef;margin-top:24px}
footer code{display:block;white-space:normal;overflow-wrap:anywhere}
@media print{body{background:white}main{max-width:none;padding:10px}figure,dl div,tr,footer{break-inside:avoid}h2{break-after:avoid}summary{display:none}}
`
function plot(trace,tr){
  const {rows,last,x,y,low,high,min,max,lines,reading,precise,position,title,labels,help}=trace
  const tick=(x,y,t,anchor='start')=>`<text x="${x}" y="${y}" text-anchor="${anchor}" font-size="14" fill="#435676">${escape(t)}</text>`
  const colors=['#125da7','#aa4916']
  const curves=lines.map((_,i)=>{
    const points=rows.map((row,j)=>(103+2*x(j))+','+(36+2*y(row[i+1]))).join(' ')
    return `<g stroke="${colors[i]}"><path d="M${105+i*230} 15h34" stroke-width="3" stroke-dasharray="${i?'7 4':'none'}"/><polyline points="${points}" fill="none" stroke-width="2.6" stroke-dasharray="${i?'7 4':'none'}"/></g>`+tick(148+i*230,20,labels[i])
  }).join('')
  const axis=high===low?tick(94,131,reading(high),'end'):tick(94,53,reading(high),'end')+tick(94,209,reading(low),'end')
  return `<h2>${escape(title)}</h2>
<figure><svg role="img" aria-label="${escape(title)}" viewBox="0 0 725 250">
<path d="M103 48H703 M103 126H703 M103 204H703" stroke="#dae2ec"/>${axis}
${low<0&&high>0?'<path d="M103 '+(36+2*y(0))+'H703" stroke="#8698ac" stroke-dasharray="4 3"/>':''}
${tick(103,234,position(rows[0][0]))}${tick(703,234,position(rows[last][0]),'end')}${curves}
</svg><figcaption>${escape(help)} ${escape(tr('Range','范围'))} ${escape(precise(min))} – ${escape(precise(max))}</figcaption></figure>
<details><summary>${escape(tr('Recorded samples','采样记录'))} · ${rows.length}</summary>
<table><thead><tr><th>${escape(tr('Sample','采样'))}</th>${labels.map(s=>'<th>'+escape(s)+'</th>').join('')}</tr></thead>
<tbody>${rows.map(([t,a,b])=>'<tr><td>'+escape(position(t))+'</td><td>'+escape(precise(a))+'</td><td>'+escape(precise(b))+'</td></tr>').join('')}</tbody></table></details>`
}

export function trialReportHtml(summary,tr,png=''){
  const {title,name,revision,plan,run,metrics,trace,grid,sources,support,inputs,warning,fieldTitle}=summary
  const table=(heading,items)=>!items.length?'':`<section><h2>${escape(heading)}</h2><dl>${items.map(({label,value,primary})=>
    `<div${primary?' class="primary"':''}><dt>${escape(label)}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl></section>`
  const image=fieldTitle&&/^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(png)
    ? `<figure><img src="${png}" alt="${escape(fieldTitle)}"/><figcaption>${escape(fieldTitle)}</figcaption></figure>`:''
  return `<!doctype html><html lang="${tr('en','zh-CN')}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>${escape(title)} · ${escape(name)}</title><style>${styles}</style></head><body><main>
<header><p>OpenFOAM Workbench · ${tr('Isolated startup trial','独立副本短试算')}</p><h1>${escape(title)}</h1><p>${escape(name)}</p></header>
<p class="note">${escape(warning)}</p>
${table(tr('Measurements','测量值'),metrics)}
<p class="muted">${escape(support)}</p>${image}
${trace?plot(trace,tr):'<p class="muted">'+tr('No verified trace available.','暂无完整可核对的曲线。')+'</p>'}
${table(tr('Confirmed inputs','已确认的输入'),inputs)}${table(tr('Checked mesh','已检查的网格'),grid)}
<footer>${[...sources,tr('Run','试算')+' · '+run,tr('Plan','方案')+' · '+plan,tr('Case','算例')+' · '+revision].map(s=>'<code>'+escape(s)+'</code>').join('')}</footer>
</main></body></html>`
}
