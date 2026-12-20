function pointStatus(p){
  return (p.locked?chip('已锁定','queued')+' ':'')+(p.drill?chip('演练'+statusNames[p.drill],p.drill):'未演练')
}
function recoveryOverview(points){
  const active=new Set(state.files.filter(f=>!f.deleted).map(f=>f.sid))
  const shares=state.shares.filter(s=>active.has(s.id))
  const covered=shares.filter(s=>points.some(p=>p.sid===s.id&&p.kind==='backup')).length
  return `<section class="panel rcCover"><header><h3>备份覆盖</h3><p>${covered} / ${shares.length} 个非空共享有独立备份 · ${points.filter(p=>p.drill==='done').length} 个恢复点最近演练通过</p></header>
    <div>${shares.map(s=>{
      const recent=points.find(p=>p.sid===s.id), backup=points.find(p=>p.sid===s.id&&p.kind==='backup')
      return `<article><b>${esc(s.name)}</b>${backup?chip('有备份'):chip(recent?'仅快照':'未保护','queued')}
        <p>${backup?'最近备份 · '+date(backup.created):recent?'最近快照 · '+date(recent.created):'建议创建第一份独立备份'}</p>
        ${button('rc-backup:'+s.id,'创建备份') }${recent?button('rc-compare:'+recent.id,'检查最新差异'):''}</article>`
    }).join('')||'<p>上传共享文件后在这里查看覆盖情况。</p>'}</div>
    <p>按恢复点记录统计。请通过差异对比和演练核对最新内容，备份包需另行下载留存。</p></section>`
}

async function recoveryAction(op,id){
  const points=state.protection.points,p=points.find(x=>x.id==id)
  if(op==='backup')return modal('创建独立备份','jobs/backup',field('sid',id)+`<p>备份「${esc(share(id).name)}」当前文件，逐份校验。最多 128 MiB、2000 份。</p>`,'提交任务')
  if(op==='drill')return modal('恢复演练 · #'+id,'jobs/drill',field('point',id)+
    `<p>${esc(p.source)} · ${p.count} 份 · ${size(p.bytes)}</p><p>逐份写入临时目录并回读校验，结束后清理。演练上限 128 MiB，不创建共享。可在任务中心查看结果。</p>`,'开始演练')
  if(op==='lock')return modal((p.locked?'解锁':'锁定')+'恢复点 #'+id,'points/'+id+'/lock',
    p.locked?field('action','unlock')+field('note',esc(p.locked))+`<p>原因为「${esc(p.locked)}」。解锁后允许手动移除，自动快照将重新参与轮换。</p>`:
      field('action','lock')+'<label>锁定原因<input name="note" maxlength="80" required></label><p>阻止手动移除和自动轮换。不能防止底层对象损坏。</p>',p.locked?'确认解锁':'确认锁定')
  if(op!=='compare')return
  const peers=points.filter(x=>p.sid&&x.sid===p.sid&&x.id!==p.id)
  modal('对比与多选恢复 · #'+id,'jobs/restore',field('point',id)+field('batch',1)+
    `<div class="rcCompare"><p>左侧为恢复点 #${id} · ${esc(p.source)}。按完整文件名及内容摘要比较，改名计为两条。</p>
    <div class="rcPair"><label>右侧对比对象<select id="rcOther" ${p.sid?'':'disabled'}><option value="">${p.sid?'当前共享':'外部导入 · 无来源共享'}</option>
    ${peers.map(x=>`<option value="${x.id}">#${x.id} · ${date(x.created)}</option>`).join('')}</select></label>
    <label>按文件名筛选<input type="search" id="rcSearch" placeholder="输入关键词"></label></div>
    <div class="rcTools"><label><input type="checkbox" id="rcDiff">隐藏相同</label><button type="button" id="rcAll">全选可恢复项</button><button type="button" id="rcReset">清空</button></div>
    <div id="rcRows"></div><p id="rcSum" aria-live="polite"></p>
    <div class="rcPair"><label>目标存储池<select name="pool" required>${options(state.pools.filter(x=>x.online),1)}</select></label>
    <label>新私有共享<input name="name" required value="选取恢复-${id}-${Math.floor(Date.now()/1000)}"></label></div>
    <small>最多选 500 份。仅恢复左侧副本，默认关闭 SMB，保留原共享。</small></div>`,'恢复所选文件')
  const form=$('dialog form'),submit=form.querySelector('.primary'),box=$('#rcRows')
  let rows=[],seq=0
  function summary(){
    const picks=[...box.querySelectorAll('input:checked')]
    const total=picks.reduce((a,b)=>a+Number(b.dataset.bytes),0)
    const pool=state.pools.find(x=>x.id==form.elements.pool.value)
    const over=pool&&pool.quota&&pool.used+total>pool.quota
    form.querySelector('#rcSum').textContent=`已选 ${picks.length} 份 · ${size(total)}${over?' · 超出逻辑配额':picks.length>500?' · 请选择最多 500 份':''}`
    submit.disabled=!picks.length||picks.length>500||!!over
  }
  function filter(){
    const q=$('#rcSearch').value.toLowerCase()
    box.querySelectorAll('label').forEach((el,n)=>{
      el.hidden=($('#rcDiff').checked&&rows[n].status==='相同')||!rows[n].name.toLowerCase().includes(q)
      if(el.hidden)el.querySelector('input').checked=false
    })
    summary()
  }
  async function loadRows(){
    const current=++seq
    box.textContent='正在读取清单…'
    summary()
    try{
      const result=await api('points/'+id+'/compare?other='+$('#rcOther').value)
      if(current!==seq||!form.isConnected||!$('dialog').open)return
      rows=result.rows
      box.innerHTML=rows.map(r=>`<label><input type="checkbox" name="items" value="${r.index}" data-bytes="${r.size}" ${r.index===null?'disabled':''}>
        <span>${esc(r.name)}<small>${r.size===null?'—':size(r.size)}　/　${r.other===null?'—':size(r.other)}</small></span>${chip(r.status,r.status==='相同'?'done':r.status==='仅对方'?'queued':'running')}</label>`).join('')
      filter()
    }catch(e){if(current===seq)box.textContent=e.message}
  }
  $('#rcOther').onchange=loadRows
  $('#rcSearch').oninput=filter
  $('#rcDiff').onchange=filter
  $('#rcAll').onclick=()=>{box.querySelectorAll('label:not([hidden]) input:enabled').forEach(x=>x.checked=true);summary()}
  $('#rcReset').onclick=()=>{box.querySelectorAll('input').forEach(x=>x.checked=false);summary()}
  form.onchange=summary
  await loadRows()
}
