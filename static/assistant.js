// Results are scoped to this page and account. No localStorage or external endpoints.
const aiExamples=['集合时间是什么时候？','活动预算合计多少元？','大风停航怎么办？']
const aiButton=(op,label,cls='')=>button('ai-'+op,label,cls)
const aiFile=id=>state.files.find(f=>f.id==id&&!f.deleted)
const aiReadable=f=>f.size<=262144&&/\.(txt|md|markdown|log|json|yaml|yml|ini|rst|srt|csv|tsv|docx)$/i.test(f.name)
const aiUnit=f=>/\.docx$/i.test(f.name)?'段':'行'
const aiDocs=()=>state.files.filter(f=>!f.deleted&&aiReadable(f))
const aiStarred=id=>state.assistant.stars.includes(Number(id))
const aiData=fields=>{
  const data=new FormData()
  for(const [name,value] of Object.entries(fields))data.set(name,value)
  return data
}
const aiPost=(path,fields)=>api('assistant/'+path,aiData(fields))
let aiResult=null, aiRunning=null, aiReader=null, aiView=0

function aiCancel(){
  const token=aiRunning
  aiRunning=null
  if(token)aiPost('cancel',{token}).catch(()=>{})
}
function resetAssistant(){
  aiCancel()
  aiResult=aiReader=null
  aiView++
  if($('dialog .aiDialog')){$('dialog').close();$('dialog').replaceChildren()}
}
function assistantButtons(){
  const samples=state.demo&&state.users&&!state.assistant.sample
  return (samples?aiButton('samples',icon('plus')+'导入演示资料','primary'):'')+
    aiButton('space',icon('drive')+'空间分析','outline')+
    aiButton('compare',icon('compare')+'文档对比','outline')
}
function aiType(f){
  const ext=f.name.split('.').pop().toUpperCase()
  const label=['DOCX','TXT','MD','TSV','CSV','LOG','JSON'].includes(ext)?ext:'FILE'
  return `<span class="aiType ai${label}">${label}</span>`
}
function aiStar(id){
  const active=aiStarred(id)
  return `<button type="button" data-action="ai-star:${id}" class="aiStar ${active?'saved':''}" title="${active?'取消收藏':'收藏文件'}" aria-label="${active?'取消收藏':'收藏文件'}" aria-pressed="${active}">${icon('star')}</button>`
}
function aiPersonal(){
  const {stars,history}=state.assistant
  const saved=stars.map(aiFile).filter(Boolean)
  return `<section><header><h3>${icon('star')} 我的收藏</h3><span>${saved.length}</span></header>
    <div class="aiShelf">${saved.map(f=>`<div>${aiReadable(f)?aiButton('open:'+f.id,esc(f.name)) : `<a href="/api/download/${f.id}">${esc(f.name)}</a>`}${aiStar(f.id)}</div>`).join('')||'<p>点击文件旁的星标即可收藏。</p>'}</div></section>
    <section><header><h3>${icon('clock')} 查询历史</h3>${history.length?aiButton('clear','清空'):''}</header>
    <div class="aiShelf">${history.map(h=>`<div>${aiButton('repeat:'+h.id,icon(h.mode==='ask'?'assistant':'search')+esc(h.query))}<button type="button" aria-label="删除此记录" data-action="ai-remove:${h.id}">×</button></div>`).join('')||'<p>勾选「记住查询」后，这里会保留最近 12 条问题或关键词。</p>'}</div></section>
    <div class="aiScope">${icon('protect')}<div><b>仅在本地处理</b><p>只检索你有权读取的共享文件。私人图库、回收站与离线卷不参与检索。</p>${aiButton('help','格式与用量限制 →')}</div></div>`
}
function aiRecent(){
  const docs=aiDocs()
  const seed=state.demo&&state.users&&!state.assistant.sample
  return `<section class="aiRecent"><header><h3>最近的文档</h3>${button('folder','共享文件 →')}</header>
    ${docs.slice(0,8).map(f=>`<div class="aiDoc">${aiType(f)}<div>${aiButton('open:'+f.id,esc(f.name),'aiTitle')}<p>${esc(share(f.sid).name)} · ${size(f.size)}</p></div>${aiStar(f.id)}</div>`).join('')||
    empty('暂无可预览文档',seed?'导入 6 份虚构的海岛观测资料，体验问答和清单对比。':'向共享目录上传 TXT、Markdown、CSV 或小型 DOCX 文档。')}</section>`
}
function assistantPage(){
  const demo=state.demo&&state.shares.some(s=>s.name==='海岛观测队')
  return `<section class="aiQuery">
    <form id="aiForm" autocomplete="off">
      <div class="aiModes"><div>${aiButton('mode:ask',icon('assistant')+'问文件','active')}${aiButton('mode:find',icon('search')+'搜文件')}</div>
      <span>${icon('protect')} 离线检索</span></div>
      <input type="hidden" name="mode" value="ask">
      <div class="aiInput"><input type="search" maxlength="120" name="q" aria-label="查询内容" placeholder="输入问题，从文档中查找原文回答" required>
      <button class="primary">${icon('search')}<span>提问</span></button></div>
      <div class="aiFilters">
      <select aria-label="检索共享" name="sid"><option value="0">全部共享</option>${options(state.shares)}</select>
      <select aria-label="文件格式" name="kind"><option value="all">全部格式</option><option value="text">文本与笔记</option><option value="sheet">CSV / TSV</option><option value="docx">Word 文档</option><option value="other">其他文件名</option></select>
      <select aria-label="更新范围" name="days"><option value="0">不限时间</option><option value="7">近 7 天</option><option value="30">近 30 天</option><option value="365">近一年</option></select>
      <label><input type="checkbox" name="stars" value="1">仅收藏</label>
      <label><input type="checkbox" name="remember" value="1">记住查询</label></div>
    </form>
    ${demo?`<div class="aiTopics"><span>试着问</span>${aiExamples.map((q,i)=>aiButton('example:'+i,esc(q))).join('')}</div>`:''}
    </section>
    <div class="aiGrid"><div id="aiOutput" aria-live="polite">${aiRecent()}</div><div id="aiPersonal">${aiPersonal()}</div></div>`
}
function aiMark(text,terms){
  if(!terms.length)return esc(text)
  const pattern=terms.slice().sort((a,b)=>b.length-a.length).map(term=>term.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')
  const re=new RegExp(pattern,'giu')
  let result='',size=0,n=0
  for(const hit of text.matchAll(re)){
    result+=esc(text.slice(size,hit.index))+'<mark>'+esc(hit[0])+'</mark>'
    size=hit.index+hit[0].length
    if(++n>=120)break
  }
  return result+esc(text.slice(size))
}
function aiResults(data){
  const {items,stats,terms,total,mode}=data
  const ask=mode==='ask'
  const details=[`已读 ${stats.documents||0} 份正文`]
  if(stats.names)details.push(`${stats.names} 份仅文件名`)
  if(stats.offline)details.push(`${stats.offline} 份离线`)
  if(stats.invalid)details.push(`${stats.invalid} 份读取失败`)
  if(stats.over)details.push('已达 8 MiB 读取上限')
  if(data.limited)details.push('只检查最近 500 份')
  if(total>items.length)details.push('只显示前 30 份')
  const refs=items.some(f=>f.hits.length)
  return `<section class="aiMatches">
    <header><div><h3>${ask?'原文回答':'检索结果'} <span>${total} 份文件</span></h3>
    <p>${details.join(' · ')} · ${data.ms} ms</p></div>${aiButton('reset','重置')}</header>
    ${aiHighlights(data)}
    ${!items.length?empty(ask?'没有找到相关原文':'没有匹配的文件','试试更短的关键词、扩大共享范围或切换到搜文件。'):''}
    ${items.map((f,i)=>`<article>
      <div class="aiDoc">${aiType(f)}<div>
      ${aiReadable(f)&&!f.note?aiButton('open:'+f.id,aiMark(f.name,terms),'aiTitle'):`<b>${aiMark(f.name,terms)}</b>`}
      <p>${esc(f.folder)} · ${size(f.size)} · ${date(f.mtime)} ${esc(f.note)}</p></div>
      ${aiStar(f.id)}<a class="aiDownload" aria-label="下载文件" title="下载文件" href="/api/download/${f.id}">${icon('download')}</a></div>
      ${f.hits.map((h,j)=>`<div class="aiQuote">
        <input type="checkbox" name="ref" aria-label="选择摘录 ${i+1}-${j+1}" value="${f.id}:${f.sha}:${h.line}:${h.start}">
        <div>${aiMark(h.text,terms)} ${aiButton('cite:'+i+'-'+j,`第 ${h.line} ${aiUnit(f)} ↗`)}</div></div>`).join('')}
      </article>`).join('')}
    ${refs?`<div class="aiExport"><label><input type="checkbox" id="aiAll">全选摘录</label>
      ${aiButton('review','预审摘录')}${aiButton('export',icon('download')+'导出摘录','primary')}</div>`:''}
    </section>`
}
function aiSetMode(mode){
  const ask=mode==='ask'
  const form=$('#aiForm')
  form.elements.mode.value=mode
  for(const b of form.querySelectorAll('.aiModes button'))b.classList.toggle('active',b.dataset.action==='ai-mode:'+mode)
  form.elements.q.placeholder=ask?'输入问题，从文档中查找原文回答':'搜索文件名和正文，多个关键词用空格分隔'
  form.querySelector('.primary span').textContent=ask?'提问':'搜索'
  form.querySelector('option[value=other]').disabled=ask
  if(ask&&form.elements.kind.value==='other')form.elements.kind.value='all'
}
function aiSyncSelection(){
  const refs=document.querySelectorAll('#aiOutput [name=ref]')
  if(!refs.length)return
  const n=Array.from(refs).filter(el=>el.checked).length
  $('#aiAll').checked=n===Math.min(12,refs.length)
  $('#aiAll').indeterminate=n>0&&!$('#aiAll').checked
  const btn=$('[data-action="ai-export"]')
  btn.disabled=n===0
  $('[data-action="ai-review"]').disabled=n===0
  btn.innerHTML=icon('download')+'导出摘录'+(n?' ('+n+')':'')
}
document.addEventListener('change',e=>{
  if(e.target.id==='aiAll'){
    document.querySelectorAll('#aiOutput [name=ref]').forEach((el,i)=>el.checked=e.target.checked&&i<12)
    aiSyncSelection()
  }else if(e.target.name==='ref'){
    if(document.querySelectorAll('#aiOutput [name=ref]:checked').length>12){
      e.target.checked=false
      notify('每次最多导出 12 条摘录')
    }
    aiSyncSelection()
  }
})
function aiStatus(message){
  if($('#aiOutput'))$('#aiOutput').innerHTML=`<section class="aiStatus"><p>${esc(message)}</p>${aiButton('reset','返回文档')}</section>`
}
async function aiSubmit(form){
  if(aiRunning)return
  const token=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')
  const data=new FormData(form)
  data.set('token',token)
  aiRunning=token
  aiResult=null
  $('#aiOutput').innerHTML=`<section class="aiStatus"><p>正在检索授权文档…</p>${aiButton('cancel','取消查询','outline')}</section>`
  try{
    const result=await api('assistant/search',data)
    if(aiRunning!==token||page!=='assistant')return
    aiResult=result
    state.assistant=result.personal
    $('#aiPersonal').innerHTML=aiPersonal()
    $('#aiOutput').innerHTML=aiResults(result)
    aiSyncSelection()
  }catch(err){
    if(token===aiRunning)aiStatus(err.message)
  }finally{
    if(token===aiRunning)aiRunning=null
  }
}

function aiDialog(title,body){
  modal(title,'',`<div class="aiDialog">${body}<div class="aiWarning" role="alert"></div></div>`)
}
async function aiPreview(file,line=1){
  if(!file)throw Error('文档列表已变化，请重新打开助手')
  const version=++aiView
  const result=await aiPost('preview',{id:file.id,sha:file.sha,line})
  if(version!==aiView)return
  const {file:f,start,count,lines}=result
  aiReader=f
  const unit=aiUnit(f)
  const terms=aiResult?.terms||[]
  aiDialog(f.name,`<div class="aiReader">
    <div class="aiBar"><p>${esc(f.folder)} · ${size(f.size)} · 共 ${count} ${unit}</p><a href="/api/download/${f.id}">${icon('download')}下载原件</a></div>
    <div class="aiPaper">${lines.map((s,i)=>`<div class="${start+i+1===line?'aiFocus':''}"><span>${start+i+1}</span><div>${aiMark(s,terms)}</div></div>`).join('')||'<p>正文为空</p>'}</div>
    <div class="aiBar">${start>0?aiButton('turn:'+Math.max(1,start-59),'上一页'):''}
    <label>第<input aria-label="跳转位置" id="aiLine" type="number" min="1" max="${Math.max(1,count)}" value="${line}">${unit}${aiButton('jump','跳转')}</label>
    ${start+60<count?aiButton('turn:'+(start+61),'下一页'):''}</div>
  </div>`)
  const focused=$('.aiFocus')
  if(focused)$('.aiPaper').scrollTop=Math.max(0,focused.offsetTop-80)
}
function aiPick(left,right){
  const docs=aiDocs().sort((a,b)=>a.name.localeCompare(b.name,'zh-CN',{numeric:true}))
  if(docs.length<2){
    aiDialog('文档对比','<p>请先准备两份可读取的共享文档。演示资料包含两版物资清单。</p>')
    return
  }
  const a=left||docs.find(f=>f.name==='物资清单 v1.txt')?.id||docs[0].id
  const b=right||docs.find(f=>f.id!=a&&f.name==='物资清单 v2.txt')?.id||docs.find(f=>f.id!=a).id
  const names=docs.map(f=>({id:f.id,name:share(f.sid).name+' / '+f.name}))
  aiDialog('文档对比',`<div class="aiDiff">
    <div class="aiPair"><label>原文档<select id="aiLeft">${options(names,a)}</select></label>
    <label>修订文档<select id="aiRight">${options(names,b)}</select></label></div>
    <div class="aiBar"><p>仅展示发生变化的行或段落，每份最多 600 行。</p>${aiButton('diff','开始对比','primary')}</div>
    <div id="aiChanges" aria-live="polite"></div></div>`)
}
async function aiDiff(){
  const left=aiFile($('#aiLeft').value),right=aiFile($('#aiRight').value)
  const target=$('#aiChanges')
  const key=++aiView
  target.textContent='正在核对两份文档…'
  const data=await aiPost('compare',{left:left.id,right:right.id,left_sha:left.sha,right_sha:right.sha})
  if(key!==aiView||!target.isConnected)return
  const cell=(v,prefix)=>v?`<div><span>${prefix} ${v[0]}</span><div>${esc(v[1])}</div></div>`:'<div></div>'
  target.innerHTML=`<b>${data.changes.length?'共 '+data.changes.length+' 处差异':'两份文档的正文一致'}</b>
    <div class="aiPatch">${data.changes.map(c=>`<div class="aiPair">${cell(c.before,'−')}${cell(c.after,'+')}</div>`).join('')}</div>`
}
document.addEventListener('change',e=>{
  if(['aiLeft','aiRight'].includes(e.target.id)){
    aiView++
    $('#aiChanges').replaceChildren()
    $('.aiWarning').textContent=''
  }
})
$('dialog').addEventListener('close',()=>{
  if(!$('dialog').open&&$('dialog .aiDialog')){
    aiView++
    aiReader=null
    $('dialog').replaceChildren()
  }
})
async function aiExport(preview=false){
  const data=aiData({q:aiResult.q})
  document.querySelectorAll('#aiOutput [name=ref]:checked').forEach(input=>data.append('ref',input.value))
  const result=await api('assistant/report',data)
  if(preview){
    aiDialog('摘录预审',`<p>以下内容仅在本机显示。确认下载时将重新核对授权与版本，不会发送到在线模型。</p><pre class="opReview">${esc(result.markdown)}</pre>${aiButton('approve','确认下载','primary')}`)
    return
  }
  if($('dialog .opReview')&&$('dialog .opReview').textContent!==result.markdown)throw Error('原文信息已变更，请重新预审')
  const link=document.createElement('a')
  link.download='屿存-文件摘录.md'
  link.href=URL.createObjectURL(new Blob([result.markdown],{type:'text/markdown;charset=utf-8'}))
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),2000)
}
async function assistantAction(op,id){
  try{
    if(op==='help'){
      aiDialog('检索范围与限制',`<p>问文件按关键词匹配原句，引用标明行号或 Word 段落号。搜文件可同时匹配文件名和正文，空格分隔的词需全部出现。请结合上下文核对结果。</p>
      <p>正文支持 UTF-8、GB18030 编码的文本、Markdown、日志、CSV、TSV、JSON 和小型 DOCX 的主文档。单份上限 256 KiB、12,000 行。PDF、图片及其他类型只匹配文件名。</p>
      <p>每次检查最多 500 份文件，读取原件最多 8 MiB，约 5 秒超时，展示最相关的 30 份。每次最多导出 12 条原文摘录。</p>
      <p>查询历史仅在勾选后按账号保存，可随时清空。不会向网上发送问题或文档，也不会修改原件。</p>`)
    }
    if(op==='samples'){
      await aiPost('samples',{})
      resetAssistant()
      await refresh()
      notify('已在新共享「海岛观测队」创建 6 份演示资料')
    }
    if(op==='mode'){
      aiSetMode(id)
      $('#aiForm [name=q]').focus()
    }
    if(op==='example'||op==='repeat'){
      const form=$('#aiForm')
      const h=op==='repeat'?state.assistant.history.find(item=>item.id==id):{mode:'ask',query:aiExamples[id]}
      aiSetMode(h.mode)
      form.elements.q.value=h.query
      await aiSubmit(form)
    }
    if(op==='cancel'&&aiRunning){
      const token=aiRunning
      const result=await aiPost('cancel',{token})
      if(result.cancelled&&aiRunning===token){
        aiRunning=null
        aiStatus('已取消本次查询')
      }
    }
    if(op==='reset'){
      aiResult=null
      $('#aiForm').reset()
      aiSetMode('ask')
      $('#aiOutput').innerHTML=aiRecent()
    }
    if(['clear','remove','star'].includes(op)){
      const next=await (op==='star'?aiPost('star',{id,value:aiStarred(id)?0:1}):aiPost('history',{id:id||0}))
      if(page!=='assistant')return
      state.assistant=next
      $('#aiPersonal').innerHTML=aiPersonal()
      if(op==='star'){
        for(const b of document.querySelectorAll(`#aiOutput [data-action="ai-star:${id}"]`))b.outerHTML=aiStar(id)
        if(aiResult&&$('#aiForm [name=stars]').checked)await aiSubmit($('#aiForm'))
      }
    }
    if(op==='open')await aiPreview(aiResult?.items.find(f=>f.id==id)||aiFile(id))
    if(op==='cite'){
      const [fileIndex,hitIndex]=id.split('-')
      const f=aiResult.items[fileIndex]
      await aiPreview(f,f.hits[hitIndex].line)
    }
    if(op==='jump'&&$('#aiLine').reportValidity())await aiPreview(aiReader,Number($('#aiLine').value))
    if(op==='turn')await aiPreview(aiReader,Number(id))
    if(op==='compare')aiPick()
    if(op==='space')await aiSpace($('#aiForm [name=sid]').value)
    if(op==='diff')await aiDiff()
    if(op==='export')await aiExport()
    if(op==='review')await aiExport(true)
    if(op==='approve'){await aiExport();$('dialog').close()}
  }catch(err){
    if($('dialog[open] .aiWarning')){
      if($('#aiChanges'))$('#aiChanges').replaceChildren()
      $('.aiWarning').textContent=err.message
    }else notify(err.message)
  }
}

function aiHighlights(data){
  if(!data.highlights.length)return ''
  const seen=new Map()
  for(const h of data.highlights){
    if(!seen.has(h.value))seen.set(h.value,[])
    seen.get(h.value).push(h)
  }
  return `<div class="aiFacts">${icon('assistant')}<span>原文中的${data.highlights[0].label}</span>
    ${Array.from(seen,([value,list])=>`<div><b>${esc(value)}</b>${list.map(h=>
      `<button type="button" title="${esc(data.items[h.file].name)}" data-action="ai-cite:${h.file}-${h.hit}">[${h.file+1}]</button>`).join('')}</div>`).join('')}
    ${seen.size>1?'<span>请核对不同出处</span>':''}</div>`
}
async function aiSpace(sid){
  const version=++aiView
  const data=await aiPost('space',{sid})
  if(version!==aiView)return
  const fileRow=f=>`<div class="aiSpaceRow">${aiType(f)}<div>${esc(f.name)}<p>${esc(f.folder)}</p></div><b>${size(f.size)}</b>
    <a href="/api/download/${f.id}" aria-label="下载 ${esc(f.name)}">${icon('download')}</a></div>`
  aiDialog('空间分析',`<div class="aiSpace">
    <div class="aiBar"><select id="aiScope" aria-label="分析共享"><option value="0">全部共享</option>${options(state.shares,sid)}</select>
    <p>在线共享 · ${data.count} 个文件${data.offline?' · 离线跳过 '+data.offline+' 个':''}</p></div>
    ${data.limited?'<div class="notice">仅统计按大小排序的前 5,000 个候选文件。</div>':''}
    <div class="aiUsage"><div>逻辑大小<b>${size(data.total)}</b></div>
    <div>重复内容<b>${data.group_count} 组</b></div><div>重复副本大小<b>${size(data.repeated)}</b></div></div>
    ${data.categories.map(([type,bytes])=>`<div class="aiCategory"><span>${type}</span><progress max="${data.total||1}" value="${bytes}"></progress><b>${size(bytes)}</b></div>`).join('')}
    <p>按已记录的 SHA-256 和大小分组，只统计可读共享中的文件。副本可能共用底层对象，重复大小不代表可释放空间。</p>
    <h3>重复文件${data.group_count>20?' · 前 20 组':''}</h3>
    ${data.duplicates.map(d=>`<div class="aiGroup"><b>${d.count} 个文件 · 重复 ${size(d.redundant)}${d.count>12?' · 仅列出前 12 份':''}</b>${d.files.map(fileRow).join('')}</div>`).join('')||'<p>当前范围内没有发现相同内容。</p>'}
    <h3>大文件排行 · 最多 10 份</h3>${data.largest.map(fileRow).join('')||'<p>没有在线文件。</p>'}
    </div>`)
  $('#aiScope').onchange=e=>aiSpace(e.target.value).catch(err=>notify(err.message))
  $('dialog').scrollTop=0
}
