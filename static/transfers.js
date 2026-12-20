// Files remain browser-owned. Only the originating account may resume a queued job.
let txList=[], txCurrent=null, txSeq=0, txTarget, txPolicy='keep', txFilter='all', txRate=0
const txExamples=[
  ['海岛观测记录.txt','观测组演示记录\n地点：东码头\n人数：12'],
  ['样例数据包.bin',4194304],['潮汐记录.csv','日期,风速,潮位\n周六,3,1.2'],
  ['设备采样.bin',2097152],['行前清单.md','# 行前清单\n望远镜、记录板、防水袋']
]
const txSample=([name,content])=>new File([typeof content==='number'?new Uint8Array(content).fill(65):content],name)
const txExample=t=>state.demo&&txExamples.find(([name])=>name===t.name)
const txAct=(key,label,cls='')=>button('tx-'+key,label,cls)
const txStatus={ready:'待开始',queued:'排队中',hashing:'计算摘要',sending:'上传中',checking:'校验中',paused:'已暂停',
  missing:'待重选',failed:'失败',done:'已完成',skipped:'已跳过',retry:'重试中'}
const txEnded=t=>['done','skipped'].includes(t.status)
const liveInShare=()=>state.files.filter(f=>f.sid==sid&&!f.deleted)
function resetTransfers(){
  txList=[]
  txCurrent=txTarget=null
  txPolicy='keep'
  txRate=0
  txFilter='all'
  if($('dialog .txArchive')){$('dialog').close();$('dialog').replaceChildren()}
}
function restoreTransfers(){
  const server=state.transfers.items
  if(!writable().some(s=>s.id==txTarget))txTarget=writable().find(s=>s.id==sid)?.id||writable()[0]?.id
  txList=txList.filter(t=>writable().some(s=>s.id===t.sid)&&(t.file||t.status==='skipped'||server.some(r=>r.token===t.token)))
  for(const record of server){
    let t=txList.find(item=>item.token===record.token)
    if(t===txCurrent)continue
    if(!t){
      t={id:++txSeq,uid:state.user.id,policy:'keep',status:'missing'}
      txList.push(t)
    }
    Object.assign(t,record)
    if(record.fid){t.status='done';t.file=null}
  }
}
function transferButtons(){
  return (writable().length&&state.demo?txAct('sample',icon('plus')+'添加演示文件','outline'):'')+
    button('folder',icon('folder')+'共享文件','outline')
}
function transferPage(){
  if(!writable().length)return empty('没有可写的共享目录','可从「共享文件」中选择已授权的文件进行批量下载。')
  return `<div class="txTop">
    <section class="txSetup">
      <div class="txFields"><label>上传至<select id="txTarget">${options(writable(),txTarget)}</select></label>
        <label>遇到同名文件<select id="txPolicy"><option value="keep">保留两份</option><option value="skip" ${txPolicy==='skip'?'selected':''}>跳过</option></select></label>
        <label>上传限速<select id="txRate">${[0,1,4,10].map(n=>`<option value="${n}" ${n===txRate?'selected':''}>${n?n+' MiB/s':'不限速'}</option>`).join('')}</select></label></div>
      <div id="txDrop"><i>${icon('upload')}</i><div><b>拖放文件到这里</b><p>每份最多 64 MiB · 一次最多 24 份</p></div>
      ${txAct('pick','选择文件','outline')}<input id="txPicker" type="file" multiple hidden></div>
      <input type="file" id="txReplace" hidden>
    </section>
    <section id="txStats">${txStats()}</section></div>
    <section class="txPanel" id="txPanel">${txPanel()}</section>
    <div class="txNote">${icon('protect')}<p>切换页面会暂停队列。刷新后，在同一次演示中重选原文件可继续上传，暂存保留 24 小时。未开始的文件需重新添加。</p></div>`
}
function txStats(){
  const items=txList.filter(t=>t.status!=='skipped')
  const total=items.reduce((s,t)=>s+t.size,0)
  const sent=items.reduce((s,t)=>s+t.offset,0)
  const done=items.filter(t=>t.status==='done').length
  const percent=total?Math.floor(sent*100/total):done&&done===items.length?100:0
  return `<div><b>传输进度</b><span>${percent}%</span></div><h2>${size(sent)} <span>/ ${size(total)}</span></h2>
    <progress max="100" value="${percent}"></progress>
    <div><p>完成 ${done} / ${items.length} 份</p><p>${txCurrent&&txCurrent.speed?size(txCurrent.speed)+'/s':'SHA-256 校验'}</p></div>`
}
function txRow(t){
  const key=':'+t.id, running=t===txCurrent
  let actions=''
  if(t.status==='done')actions=`<a href="/api/download/${t.fid}">${icon('download')}下载</a>`
  else if(t.status!=='skipped'){
    if(running||t.status==='queued')actions=txAct('pause'+key,'暂停')
    else if(!t.file)actions=(txExample(t)?txAct('regenerate'+key,'重建样例'):'')+txAct('replace'+key,'重选原件')
    else actions=txAct('resume'+key,t.status==='failed'?'重试':t.status==='ready'?'开始':'继续')
    actions+=txAct('cancel'+key,'取消','txCancel')
  }
  const progress=t.size?Math.floor(100*t.offset/t.size):t.status==='done'?100:0
  const detail=t.status==='failed'?t.error:t.status==='skipped'?'同名文件已存在':
    t.status==='done'?'校验通过':t.stopping?'正在暂停':t.status==='retry'?'正在重连':size(t.offset)+' / '+size(t.size)
  return `<div class="txRow ${t.status}" data-job="${t.id}">
    <div class="txName"><i>${icon(t.status==='done'?'check':'file')}</i><div><b>${esc(t.name)}</b>
    <p>${esc(share(t.sid)?.name||'')} · ${size(t.size)} · ${t.policy==='skip'&&!txEnded(t)?'同名跳过':txEnded(t)?'分块传输':'保留两份'}</p></div></div>
    <div class="txDetail"><div><span>${txStatus[t.status]}</span><p>${esc(detail)}</p></div>
    <progress max="100" value="${progress}"></progress></div><div class="txControls">${actions}</div></div>`
}
function txPanel(){
  const todo=txList.filter(t=>!txEnded(t)), done=txList.length-todo.length
  const items=txFilter==='all'?txList:txFilter==='open'?todo:txList.filter(txEnded)
  return `<header><h3>传输队列</h3><div>
    ${done?txAct('clear','清除记录'):''}
    ${txCurrent?txAct('stop',icon('pause')+'全部暂停','outline'):
      `<button type="button" class="primary" data-action="tx-start" ${todo.some(t=>t.file)?'':'disabled'}>${icon('play')}全部开始</button>`}</div></header>
    <div class="txTabs">${[['all','全部',txList.length],['open','未完成',todo.length],['done','已结束',done]].map(([key,label,n])=>
      txAct('filter:'+key,label+' '+n,txFilter===key?'active':'')).join('')}</div>
    ${items.map(txRow).join('')||empty(txFilter==='all'?'还没有传输任务':'该分类下没有任务',txFilter==='all'?'选择文件后，点击「全部开始」。':'')}`
}
function txDraw(){
  if(page!=='transfers'||!$('#txPanel'))return
  $('#txPanel').innerHTML=txPanel()
  $('#txStats').innerHTML=txStats()
}
function txAdd(files,target=txTarget,policy=txPolicy){
  if(!files.length)return
  if(files.length>24||txList.filter(t=>!txEnded(t)).length+files.length>36)throw Error('一次最多 24 份，未完成队列最多 36 份')
  const incoming=[]
  for(const file of files){
    if(file.size>state.transfers.limit)throw Error(file.name+' 超过 64 MiB，请重新选择')
    incoming.push({uid:state.user.id,id:++txSeq,sid:Number(target),name:file.name,size:file.size,file,policy,status:'ready',offset:0})
  }
  txList.unshift(...incoming)
  txFilter='all'
  txDraw()
  return incoming
}
async function transferFromDialog(data){
  const target=Number(data.get('sid')), uid=state.user.id
  $('dialog').close()
  page='transfers'
  txTarget=target
  txPolicy='keep'
  await refresh()
  if(page!=='transfers'||state.user?.id!==uid||!writable().some(s=>s.id===target))return
  txEnqueue(txAdd(data.getAll('file'),target))
}
function txPost(path,uid,fields={}){
  const data=new FormData()
  data.set('uid',uid)
  for(const [key,val] of Object.entries(fields))data.set(key,val)
  return api('transfers/'+path,data)
}
function pauseTransfers(){
  for(const t of txList){
    if(t===txCurrent)t.stopping=true
    else if(t.status==='queued')t.status='paused'
  }
  txDraw()
}
function txEnqueue(items){
  for(const t of items)if(t!==txCurrent&&t.file&&!txEnded(t)){t.status='queued';t.error=''}
  txDraw()
  txPump()
}
async function txRequest(t,path,fields){
  const before=t.status
  for(let attempt=0;;attempt++){
    try{
      const response=await txPost(path,t.uid,fields)
      t.status=before
      return response
    }catch(err){
      if(txCurrent!==t||t.stopping||attempt>=2||!(err instanceof TypeError||[502,503,504].includes(err.status)))throw err
      t.status='retry'
      txDraw()
      await new Promise(resolve=>setTimeout(resolve,500*(attempt+1)))
      if(t.stopping||txCurrent!==t)throw err
    }
  }
}
async function txSend(t){
  const stopped=()=>t.stopping||txCurrent!==t
  if(!crypto.subtle)throw Error('请通过回环地址或 HTTPS 使用传输中心')
  t.status='hashing'
  txDraw()
  const hash=await crypto.subtle.digest('SHA-256',await t.file.arrayBuffer())
  const sha=Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('')
  if(stopped())return
  if(t.sha&&sha!==t.sha){t.file=null;throw Error('内容不符，请重选原文件')}
  t.sha=sha
  // Retry an unacknowledged finish with the same token to avoid a second copy.
  if(!t.finishing){
    const start=await txRequest(t,'start',{sid:t.sid,name:t.name,sha,size:t.size,policy:t.policy})
    if(txCurrent!==t)return
    if(start.status==='skipped'){t.status='skipped';t.file=null;return}
    t.token=start.token
    t.offset=start.offset
    txList=txList.filter(x=>x===t||x.token!==t.token)
    const began=performance.now()
    while(t.offset<t.size&&!stopped()){
      const offset=t.offset
      const chunk=t.file.slice(offset,offset+state.transfers.chunk)
      t.status='sending'
      txDraw()
      if(txRate){
        await new Promise(resolve=>setTimeout(resolve,1000*chunk.size/(txRate*1024*1024)))
        if(stopped())return
      }
      const result=await txRequest(t,t.token+'/chunk',{offset,chunk})
      if(result.offset<=offset||result.offset>t.size)throw Error('服务端进度异常，请重新续传')
      t.offset=result.offset
      t.speed=(t.offset-start.offset)*1000/Math.max(1,performance.now()-began)
    }
  }
  if(stopped())return
  t.status='checking'
  t.finishing=true
  txDraw()
  const result=await txRequest(t,t.token+'/finish',{policy:t.policy})
  Object.assign(t,result,{file:null,finishing:false})
}
async function txPump(){
  if(txCurrent||page!=='transfers')return
  const t=txList.find(x=>x.status==='queued')
  if(!t)return
  txCurrent=t
  t.stopping=false
  t.speed=0
  try{
    await txSend(t)
  }catch(err){
    if(txCurrent!==t)return
    t.error=err.message
    t.status='failed'
    if([404,410,422].includes(err.status)){t.finishing=false;t.token=null;t.offset=0}
  }finally{
    if(txCurrent===t){
      if(t.stopping&&!txEnded(t))t.status='paused'
      t.stopping=false
      if(t.cancel&&!txEnded(t)){
        t.cancel=false
        try{await txRemove(t)}catch(err){notify(err.message)}
      }
      if(txCurrent===t){
        txCurrent=null
        txDraw()
        txPump()
      }
    }
  }
}


async function txRemove(t){
  if(t.token){
    try{await txPost(t.token+'/cancel',t.uid)}
    catch(err){if(![404,410].includes(err.status))throw err}
  }
  txList=txList.filter(x=>x!==t)
  txDraw()
}
function txArchive(){
  const files=liveInShare()
  modal('批量下载','',`<div class="txArchive"><p>${esc(share(sid).name)} · 一次最多 50 份，合计不超过 64 MiB。</p>
    <label><input type="checkbox" id="txAll">全选</label>
    <div class="txFiles">${files.map(f=>`<label><input type="checkbox" name="txRef" value="${f.id}:${f.sha}" data-size="${f.size}"><span>${esc(f.name)}</span><span>${size(f.size)}</span></label>`).join('')}</div>
    <div class="txSelected"></div><div role="alert"></div>${txAct('zip',icon('download')+'下载 ZIP','primary')}</div>`)
  txCount()
}
function txCount(){
  const refs=Array.from(document.querySelectorAll('dialog [name=txRef]'))
  const chosen=refs.filter(r=>r.checked)
  const total=chosen.reduce((s,r)=>s+Number(r.dataset.size),0)
  $('#txAll').checked=refs.length===chosen.length
  $('#txAll').indeterminate=!!chosen.length&&!$('#txAll').checked
  $('.txSelected').textContent='已选 '+chosen.length+' 份 · '+size(total)
  const over=chosen.length>50||total>64*1024*1024
  $('.txArchive [role=alert]').textContent=over?'已超过打包上限，请减少文件。':''
  $('[data-action="tx-zip"]').disabled=over||!chosen.length
}
async function txZip(){
  const btn=$('[data-action="tx-zip"]')
  btn.disabled=true
  btn.textContent='正在校验并打包…'
  const data=new FormData()
  data.set('uid',state.user.id)
  data.set('sid',sid)
  document.querySelectorAll('dialog [name=txRef]:checked').forEach(r=>data.append('ref',r.value))
  try{
    const resp=await fetch('/api/transfers/archive',{method:'POST',headers:{'X-NAS':'1'},body:data})
    if(resp.status===401){$('dialog').close();await refresh();return}
    if(!resp.ok)throw Error((await resp.json()).error)
    const url=URL.createObjectURL(await resp.blob())
    setTimeout(()=>URL.revokeObjectURL(url),3000)
    if(!btn.isConnected||!$('dialog').open)return
    const link=document.createElement('a')
    link.download='共享文件.zip'
    link.href=url
    link.click()
    $('dialog').close()
  }catch(err){
    if(btn.isConnected){
      $('.txArchive [role=alert]').textContent=err.message
      btn.disabled=false
      btn.textContent='重试下载'
    }
  }
}
async function transferAction(op,id){
  const t=txList.find(item=>item.id==id)
  if(op==='pick')$('#txPicker').click()
  if(op==='sample'&&state.demo)txAdd(txExamples.map(txSample))
  if(op==='regenerate'&&txExample(t)){
    t.file=txSample(txExample(t))
    txEnqueue([t])
  }
  if(op==='start')txEnqueue(txList)
  if(op==='stop')pauseTransfers()
  if(op==='pause'){
    if(t===txCurrent)t.stopping=true
    else t.status='paused'
    txDraw()
  }
  if(op==='resume')txEnqueue([t])
  if(op==='filter'){txFilter=id;txDraw()}
  if(op==='cancel'){
    if(t===txCurrent){t.stopping=t.cancel=true;txDraw()}
    else {t.status='paused';await txRemove(t)}
  }
  if(op==='replace'){
    const input=$('#txReplace')
    input.dataset.job=id
    input.click()
  }
  if(op==='clear'){
    const ended=txList.filter(txEnded)
    await txPost('clear',state.user.id)
    txList=txList.filter(t=>!ended.includes(t))
    txDraw()
  }
  if(op==='archive')txArchive()
  if(op==='zip')await txZip()
}
document.addEventListener('change',e=>{
  const field=e.target
  try{
    if(field.id==='txTarget')txTarget=Number(field.value)
    if(field.id==='txPolicy')txPolicy=field.value
    if(field.id==='txRate')txRate=Number(field.value)
    if(field.id==='txPicker')txAdd(Array.from(field.files))
    if(field.id==='txReplace'&&field.files.length){
      const t=txList.find(x=>x.id==field.dataset.job)
      const file=field.files[0]
      if(!t||file.size!==t.size||file.name!==t.name)throw Error('请选择同名、同大小的原文件')
      t.file=file
      txEnqueue([t])
    }
    if(field.id==='txAll')document.querySelectorAll('dialog [name=txRef]').forEach(r=>r.checked=field.checked)
    if(field.id==='txAll'||field.name==='txRef')txCount()
  }catch(err){notify(err.message)}
  finally{if(['txPicker','txReplace'].includes(field.id))field.value=''}
})
for(const event of ['dragover','dragleave','drop'])document.addEventListener(event,e=>{
  if(page!=='transfers'||!$('#txDrop'))return
  e.preventDefault()
  const over=e.target.closest('#txDrop')
  $('#txDrop').classList.toggle('drag',!!over&&event==='dragover')
  if(over&&event==='drop'){
    try{txAdd(Array.from(e.dataTransfer.files))}catch(err){notify(err.message)}
  }
})

