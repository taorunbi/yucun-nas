let libSid,libTab='live',libSort='time',libQ='',libSelection=new Set(),libDoc,libPlan
const libBtn=(op,title,c='')=>button('lib-'+op,title,c)
const libMeta=f=>state.library[f.id]
const libWrite=()=>share(libSid)?.mode==='write'
function resetLibrary(){
  libSid=libDoc=libPlan=null
  libTab='live'
  libQ=''
  libSelection.clear()
  if($('dialog .libDialog')){$('dialog').close();$('dialog').replaceChildren()}
}
function libraryButtons(){
  return (state.users&&state.demo&&!state.shares.some(s=>s.name==='版本实验室')?libBtn('demo',icon('plus')+'导入版本样例','primary'):'')+button('folder',icon('folder')+'共享文件','outline')
}
function libraryPage(){
  if(!state.shares.length)return empty('暂无授权共享')
  if(!share(libSid))libSid=state.shares.find(s=>s.name==='版本实验室')?.id||sid
  libSelection.clear()
  const list=state.files.filter(f=>f.sid==libSid)
  const live=list.filter(f=>!f.deleted), bin=list.filter(f=>f.deleted)
  const sum=(arr,fn)=>arr.reduce((a,f)=>a+fn(f),0)
  const counts=[['live','当前文件',live.length+' 份',sum(live,f=>f.size),'folder'],
    ['history','历史版本',sum(live,f=>libMeta(f).count)+' 版',sum(live,f=>libMeta(f).bytes),'organize'],
    ['bin','回收站',bin.length+' 份',sum(bin,f=>libMeta(f).bytes+f.size),'bin']]
  return `<div class="libHeader"><select id="libShare" aria-label="整理共享">${options(state.shares,libSid)}</select>
    <p>${libWrite()?'可读写':'只读'} · 按逻辑大小统计，回收站含文件历史</p></div>
    <div class="libCards">${counts.map(([id,label,n,total,k])=>libBtn('tab:'+id,`<i>${icon(k)}</i><span>${label} · ${n}<b>${size(total)}</b></span>`,libTab===id?'chosen':'')).join('')}</div>
    <section class="libPanel"><header><h3>${counts.find(c=>c[0]===libTab)[1]}</h3><div><input type="search" placeholder="筛选文件名" id="libQ" value="${esc(libQ)}">
    <select id="libSort" aria-label="文件排序">${[['time','最近更新'],['name','文件名'],['size','大小优先'],['versions','历史占用']].map(([k,v])=>`<option value="${k}" ${k===libSort?'selected':''}>${v}</option>`).join('')}</select></div></header>
    <div id="libList">${libRows()}</div></section>
    <div class="libTip">${icon('protect')}<p>保存新版本前会保留原件。历史版本占用共享配额。受保护的版本不会被批量清理。</p></div>`
}
function libFiltered(){
  return state.files.filter(f=>f.sid==libSid&&!!f.deleted===(libTab==='bin')&&(libTab!=='history'||libMeta(f).count)&&f.name.toLowerCase().includes(libQ.toLowerCase())).sort((a,b)=>
    libSort==='size'?b.size-a.size:libSort==='versions'?libMeta(b).bytes-libMeta(a).bytes:libSort==='name'?a.name.localeCompare(b.name,'zh-CN'):b.mtime-a.mtime)
}
const libOps={copy:'复制到',move:'移动到',rename:'添加前缀',trash:'移至回收站',restore:'恢复选中',purge:'永久移除',prune:'清理历史'}
function libRows(){
  const list=libFiltered(),bin=libTab==='bin'
  const ops=bin?[...(libWrite()?['restore']:[]),...(state.users?['purge']:[])]:
    [...(writable().some(s=>s.id!=libSid)?['copy',...(libWrite()?['move']:[])]:[]),...(libWrite()?['rename','trash']:[]),...(state.users?['prune']:[])]
  if(!list.length)return empty('没有符合条件的文件',libTab==='live'?'可从共享文件上传，或导入版本样例。':'切换共享或筛选条件后重试。')
  return `<div class="libBar">${ops.length?`<label><input type="checkbox" id="libAll" ${libSelection.size===Math.min(50,list.length)?'checked':''}>已选 ${libSelection.size} / ${list.length}</label>
    ${ops.map(k=>`<button type="button" data-action="lib-plan:${k}" ${libSelection.size?'':'disabled'} class="${['purge','prune'].includes(k)?'libDanger':''}">${libOps[k]}</button>`).join('')}`:'只读'}</div>
    ${list.map(f=>{
      const m=libMeta(f)
      return `<div class="libRow">${ops.length?`<input type="checkbox" name="libPick" aria-label="选择 ${esc(f.name)}" value="${f.id}" ${libSelection.has(f.id)?'checked':''}>`:''}
      ${aiType(f)}<div class="libMain"><b>${esc(f.name)}</b><p>${size(f.size)} · ${date(f.mtime)}</p></div>
      <div class="libCount">${m.count?`<b>${m.count} 个历史版本</b><p>${size(m.bytes)}${m.pins?' · 已保护 '+m.pins:''}</p>`:'暂无历史'}</div>
      ${bin?'':libBtn('open:'+f.id,icon('organize')+'版本记录')}</div>`
    }).join('')}`
}
document.addEventListener('input',e=>{
  if(e.target.id==='libQ'){libQ=e.target.value;libSelection.clear();$('#libList').innerHTML=libRows()}
})
document.addEventListener('change',e=>{
  const el=e.target
  if(el.id==='libShare'){libSid=Number(el.value);sid=libSid;libQ='';render()}
  if(el.id==='libSort'){libSort=el.value;render()}
  if(el.id==='libAll'||el.name==='libPick'){
    if(el.id==='libAll')libSelection=new Set(el.checked?libFiltered().slice(0,50).map(f=>f.id):[])
    else if(!el.checked)libSelection.delete(+el.value)
    else if(libSelection.size<50)libSelection.add(+el.value)
    else notify('一次最多选择 50 份')
    $('#libList').innerHTML=libRows()
  }
})
function libModal(title,body){
  modal(title,'',`<div class="libDialog">${body}<div role="alert"></div></div>`)
}
function libTimeline(){
  const d=libDoc, edit=share(d.sid)?.mode==='write'
  libModal(d.name,`<div class="libNow"><div><small>当前版本 · ${size(d.size)}</small><p>SHA-256 ${d.sha.slice(0,16)}…</p></div><div>
    ${edit?(d.text!==null?libBtn('edit','编辑文本','outline'):'')+libBtn('upload',icon('upload')+'上传新版','primary'):''}
    <a href="/api/download/${d.id}">下载</a></div></div>
    <h3>历史版本 · ${d.versions.length}</h3>
    ${d.versions.map(v=>`<div class="libHistory"><div><b>${date(v.mtime)}</b><p>${size(v.size)} · ${v.sha.slice(0,12)}${v.pinned?' · 已保护':''}</p>${esc(v.note)}</div><div>
      ${aiReadable(d)?libBtn('diff:'+v.id,'对比'):''}<a href="/api/library/${d.id}/${v.id}/download">下载</a>
      ${edit?libBtn('pin:'+v.id,v.pinned?'解除保护':'保护')+libBtn('recover:'+v.id,'还原'):''}</div></div>`).join('')||'<p>保存新内容后，原件会出现在这里。</p>'}`)
}
async function libOpen(id){
  const data=await api('library/'+id)
  libDoc={...data,id}
  libTimeline()
}
function libPrepare(op){
  const targets=writable().filter(s=>s.id!=libSid)
  libModal(libOps[op],`<p>来自 ${esc(share(libSid).name)} · 已选 ${libSelection.size} 份。提交前会先列出变更。</p>
    ${['move','copy'].includes(op)?`<label>目标共享<select name="dest">${options(targets)}</select></label><p>只复制当前内容。有历史的文件不可直接移动。</p>`:''}
    ${op==='rename'?'<label>文件名前缀<input name="prefix" maxlength="48" placeholder="例如 存档-"></label>':''}
    ${op==='prune'?'<label>每份文件保留最近<select name="keep"><option value="1">1 版</option><option value="3">3 版</option><option value="5">5 版</option><option value="0">仅保留受保护的历史</option></select></label>':''}
    ${libBtn('preview:'+op,'预览变更','primary')}`)
}
async function libPreview(op){
  const data=new FormData($('dialog form'))
  data.set('op',op)
  for(const id of libSelection)data.append('ref',id+':'+state.library[id].stamp)
  const r=await api('library/batch',data)
  data.set('confirm',r.token)
  libPlan=data
  const clean=op==='purge'||op==='prune'
  libModal(libOps[op]+' · 确认预览',`<p>${esc(share(libSid).name)} ${data.has('dest')?' → '+esc(share(data.get('dest')).name):''} · ${r.items.length} 份 · ${size(r.total)}</p>
    <div class="libPreview">${r.items.map(i=>`<div>${esc(i.before)}${i.before!==i.after?' → '+esc(i.after):''}<span>${clean?i.count+' 项 · ':''}${size(i.bytes)}</span></div>`).join('')}</div>
    ${clean?`<div class="notice">将释放逻辑配额 ${size(r.total)}。其中 ${size(r.shared)} 的对象仍有其他引用。仅移除记录，不删除底层对象。此操作无法在此处撤销。</div>
    <label>输入“确认清理”继续<input id="libAck" autocomplete="off"></label>`:''}
    ${libBtn('commit','确认'+libOps[op],'primary')}`)
}
async function libraryAction(op,id){
  try{
    if(op==='tab'){libTab=id;libQ='';render();return}
    if(op==='demo'){
      const r=await api('library/samples',new FormData())
      libSid=sid=r.sid;libTab='live';libQ='';await refresh();return
    }
    if(op==='plan'){libPrepare(id);return}
    if(op==='preview'){await libPreview(id);return}
    if(op==='commit'){
      if($('#libAck'))libPlan.set('ack',$('#libAck').value)
      await api('library/batch',libPlan)
      $('dialog').close();await refresh();notify('批量操作已完成');return
    }
    if(op==='open'){await libOpen(id);return}
    if(op==='back'){libTimeline();return}
    const d=libDoc
    if(['edit','upload','recover'].includes(op)){
      const body=op==='edit'?`<label>UTF-8 文本 · 最多 64 KiB<textarea name="text" rows="10"></textarea></label>`:
        op==='upload'?'<label>同扩展名文件，建议小于 16 MiB<input type="file" name="file"></label>':
        `<p>将 ${date(d.versions.find(v=>v.id==id).mtime)} 的内容设为当前版本。原有内容和历史都会保留。</p>`
      libModal(d.name,body+`<label>给即将归档的当前版本添加备注<input name="note" maxlength="100"></label>
        ${libBtn('back','返回')}${libBtn('save:'+op+'-'+(id||0),op==='recover'?'确认还原':'保存新版本','primary')}`)
      if(op==='edit')$('dialog textarea').value=d.text
      return
    }
    const [action,vid]=op==='save'?id.split('-'):[op,id]
    const data=new FormData($('dialog form'))
    data.set('stamp',d.stamp);data.set('vid',vid)
    if(action==='upload'&&!data.get('file').name)throw Error('请选择文件')
    const r=await api('library/'+d.id+'/'+action,data)
    if(action==='diff'){
      libModal('历史与当前版本对比',`<div class="libDiff">${r.diff.map(s=>`<div class="${s.startsWith('+')?'add':s.startsWith('-')?'del':''}">${esc(s)}</div>`).join('')||'正文相同'}</div>${libBtn('back','返回')}`)
    }else{await refresh();await libOpen(d.id)}
  }catch(err){
    const advice=$('dialog[open] .libDialog [role=alert]')
    if(advice)advice.textContent=err.message
    else notify(err.message)
  }
}
$('dialog').addEventListener('close',()=>{
  if(!$('dialog').open&&$('dialog .libDialog')){$('dialog').replaceChildren();libDoc=libPlan=null}
})
