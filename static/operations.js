const opsBtn=(key,label,cls='')=>button('op-'+key,label,cls)
const serviceName={gallery:'照片图库',assistant:'文件助手',apps:'应用中心'}
const svcKey=()=>page==='photos'?'gallery':page
const isPaused=()=>state.services?.[svcKey()]===false
const navGroup=k=>({home:'工作台',folder:'文件与协作',ops:'系统管理',account:'账号'}[k]?`<small class="opsGroup">${{home:'工作台',folder:'文件与协作',ops:'系统管理',account:'账号'}[k]}</small>`:'')
const opsForm=(fields={})=>{
  const form=new FormData()
  for(const [k,v] of Object.entries(fields))form.set(k,v)
  return form
}
function pausedPage(){
  return `<section class="empty">${icon('pause')}<b>${tabs[page]}服务已暂停</b><p>共享文件和备份仍可使用。</p>
    ${state.users?button('ops','管理扩展服务'):button('folder','回到共享文件')}</section>`
}
function homeOps(){
  const alerts=state.ops?.alerts.filter(a=>!a.ack)||[]
  return `<div class="opsHome">${state.users?button('ops',icon('ops')+(alerts.length?alerts.length+' 项待处理告警':'查看运维状态')):''}
    ${button('account',icon('account')+'会话与交付')}
    <a href="/mobile">${icon('photos')}移动相册</a></div>`
}
function opsButtons(){
  return `<a class="outline" href="/api/ops/diagnostics">${icon('download')}诊断报告</a>`+opsBtn('scan',icon('check')+'开始巡检','primary')
}
function opsPage(){
  const {services,alerts,checks,threshold,ups}=state.ops
  const latest=checks[0],unread=alerts.filter(a=>!a.ack)
  const jobs=state.protection.jobs.filter(pending)
  const enabled=Object.values(services).filter(Boolean).length
  return `<div class="opsOverview">
    <div><small>${icon('protect')} 完整性巡检</small><b>${latest?(latest.issues?latest.issues+' 项异常':latest.objects?'校验通过':'暂无对象'):'等待首次巡检'}</b>
      <p>${latest?date(latest.ts)+' · '+size(latest.bytes):'核对已登记对象的 SHA-256'}</p></div>
    <div><small>未确认告警</small><b>${unread.length}</b>${button('ops','刷新状态 ↻')}</div>
    <div><small>扩展服务</small><b>${enabled} / 3</b><p>正在提供服务</p></div>
    <div><small>进行中任务</small><b>${jobs.length}</b>${button('tasks','任务中心 →')}</div></div>
    <div class="opsGrid"><div>
    <section><header><h3>告警中心</h3>${unread.length?opsBtn('ack:all','全部确认'):''}</header>
    ${alerts.map(a=>`<div class="opsLine"><i class="${a.level==='严重'?'urgent':'attention'}">${icon('monitor')}</i><div><b>${esc(a.title)}</b><p>${esc(a.action)}</p></div>${a.ack?chip('已确认'):opsBtn('ack:'+a.code,'确认','outline')}</div>`).join('')||
      '<p class="opsText">当前没有告警。可通过右侧的模拟供电测试告警流程。</p>'}</section>
    <section><header><h3>巡检记录</h3>${opsBtn('help','检查范围')}</header>
    ${checks.map(c=>`<div class="opsLine">${chip(c.issues?'异常 '+c.issues:c.objects?'通过':'空',c.issues?'failed':'done')}
      <div><b>${date(c.ts)}</b><p>验证 ${c.verified} / ${c.objects} 个对象 · ${size(c.bytes)}</p></div>${opsBtn('check:'+c.id,'明细')}</div>`).join('')||'<p class="opsText">开始巡检后，请在任务中心查看进度。完成后返回此页查看记录。</p>'}</section>
    <section><header><h3>扩展服务</h3><p>停用后保留数据与设置</p></header>
    ${Object.entries(services).map(([k,on])=>`<div class="opsLine"><i>${icon(k==='gallery'?'photos':k)}</i><div><b>${serviceName[k]}</b><p>${on?'可用':'已暂停 · 接口返回 503'}</p></div>${opsBtn('service:'+k,on?'暂停服务':'恢复服务','outline')}</div>`).join('')}</section>
    </div><div>
    <section><header><h3>容量预警</h3>${opsBtn('threshold','调整阈值')}</header><div class="opsText">
    <p>卷或配额使用达到 ${threshold}% 时提醒</p>
    ${state.pools.map(p=>`<div class="opsPool"><b>${esc(p.name)}</b> · ${p.online?size(p.used)+' 已用':'离线'}
      ${p.online?`<progress max="100" value="${Math.max(p.quota?p.used*100/p.quota:0,p.total?(p.total-p.free)*100/p.total:0)}"></progress>`:''}</div>`).join('')}</div></section>
    ${state.demo?`<section><header><h3>模拟供电</h3>${chip('演示','running')}</header><div class="opsText">
      <h2>${ups}%</h2><p>${ups===100?'市电正常':'电池供电'} · 不控制电脑电源</p>
      <div class="opsSwitch">${[[100,'市电'],[60,'断电'],[15,'低电量']].map(([n,label])=>opsBtn('ups:'+n,label,n===ups?'active':'')).join('')}</div></div></section>`:''}
    <section><header><h3>运维工具</h3></header><div class="opsText">
      <p>诊断报告仅含统计与状态，不含文件名、账号、访问令牌及原始日志。</p>
      ${opsBtn('routes',icon('log')+'接口目录')}${button('log',icon('clock')+'检索日志')}</div></section>
    </div></div>`
}
function accountPage(){
  const {sessions,tickets}=state
  return `<section class="opsPanel"><header><h3>我的登录会话</h3>${sessions.length>1?opsBtn('revoke:others','结束其他会话'):''}</header>
    ${sessions.map(s=>`<div class="opsLine"><i>${icon('monitor')}</i><div><b>${esc(s.device)} · #${s.id}</b>
      <p>${date(s.started)} 登录 · ${date(s.expires)} 到期</p></div>${s.active?chip('当前会话'):opsBtn('revoke:'+s.id,'结束')}</div>`).join('')}</section>
    <section class="opsPanel"><header><h3>限时交付</h3>${writable().length?opsBtn('deliver','新建交付','outline'):''}</header>
    <p class="opsText">仅交付给已有读取权限的账号。次数和有效期仅限制此入口，不改变原共享权限。撤回、文件内容变化或撤权后交付失效。</p>
    ${tickets.map(t=>`<div class="opsLine">${chip(t.sent?'已发出':'待领取',t.sent?'running':'done')}<div><b>${esc(t.name)}</b>
      <p>${t.sent?'收件人':'发件人'} ${esc(t.other)} · ${size(t.size)} · 剩余 ${t.uses} 次 · ${date(t.expires)} 到期</p></div>
      ${t.sent?opsBtn('withdraw:'+t.id,'撤回'):opsBtn('receive:'+t.id,'领取','outline')}</div>`).join('')||'<p class="opsText">暂无有效交付。</p>'}</section>`
}
function auditToolbar(){
  return `<div class="opsHome"><input id="opLog" type="search" placeholder="搜索账号、操作或对象"><span id="opMatches">最近 ${state.events.length} 条</span>${opsBtn('audit','导出筛选结果')}</div>`
}
function logMatches(){
  const q=$('#opLog').value.trim().toLowerCase()
  return state.events.filter(e=>[e.actor,e.action,e.target].join(' ').toLowerCase().includes(q))
}
document.addEventListener('input',e=>{
  if(e.target.id==='opLog'){
    const list=logMatches()
    $('#opMatches').textContent='匹配 '+list.length+' 条'
    document.querySelectorAll('#auditRows tbody tr').forEach((tr,i)=>tr.hidden=!list.includes(state.events[i]))
  }
  if(e.target.id==='opRoute'){
    const q=e.target.value.toLowerCase()
    document.querySelectorAll('.opsRoutes p').forEach(p=>p.hidden=!p.textContent.toLowerCase().includes(q))
  }
})
function opsModal(title,path,content,label){
  modal(title,path,`<div class="opsModal">${content}</div>`,label)
}
function opDownload(blob,name){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(blob)
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
async function opsAction(op,id){
  if(op==='array')return planArray()
  if(op==='team'||op==='removeTeam')return editTeam(id,op==='removeTeam')
  if(op==='password')opsModal('修改密码','account/password',`<p>修改成功后将结束其他会话，本次登录继续有效。</p>
    ${passwordField('old','当前密码',true)}
    ${passwordField('new','新密码')}
    ${passwordField('confirm','确认新密码')}`,'保存密码')
  if(op==='revoke')opsModal('结束登录会话','account/revoke',field('id',id)+'<p>选中的其他会话将需要重新登录。</p>','确认结束')
  if(op==='trace'){
    const r=await api('account/permissions/'+id)
    opsModal('权限说明 · '+r.name,'',`<p>基于角色和现有共享授权推导。实际操作还受在线状态、配额、应用授权和文件版本限制。</p>
      ${r.shares.map(s=>`<details><summary>${esc(s.name)} · ${levels[s.mode]} · ${s.reason}</summary>
      <div class="opsRights">${Object.entries(s.rights).map(([label,ok])=>chip((ok?'✓ ':'× ')+label,ok?'done':'cancelled')).join('')}</div></details>`).join('')}`)
  }
  if(op==='deliver'){
    const list=state.files.filter(f=>!f.deleted&&share(f.sid).mode==='write')
    if(!list.length)throw Error('请先上传共享文件')
    opsModal('新建限时交付','tickets',`<label>交付文件<select name="fid">${options(list.map(f=>({id:f.id,name:share(f.sid).name+' / '+f.name})),id)}</select></label>
      <input type="hidden" name="sha"><input type="hidden" name="sid">
      <label>已获授权的收件账号<input name="recipient" maxlength="32" required></label>
      <label>有效期<select name="ttl"><option value="600">10 分钟</option><option value="3600">1 小时</option><option value="86400">24 小时</option></select></label>
      <label>领取次数<select name="uses"><option>1</option><option>3</option><option>10</option></select></label>
      <p>收件人在个人中心领取，此操作不新增共享权限。</p>`,'创建交付')
    const setFile=()=>{
      const f=list.find(x=>x.id==$('dialog [name=fid]').value)
      $('dialog [name=sha]').value=f.sha
      $('dialog [name=sid]').value=f.sid
    }
    $('dialog [name=fid]').onchange=setFile
    setFile()
  }
  if(op==='withdraw')opsModal('撤回交付','tickets/'+id+'/revoke','<p>停止后续领取，已下载的副本不会被删除。</p>','确认撤回')
  if(op==='receive'){
    const t=state.tickets.find(t=>t.id==id)
    const res=await fetch('/api/tickets/'+id+'/receive',{method:'POST',headers:{'X-NAS':'1'}})
    if(res.ok)opDownload(await res.blob(),t.name)
    else notify((await res.json()).error)
    await refresh()
  }
  if(op==='audit')opDownload(new Blob([JSON.stringify(logMatches(),null,2)],{type:'application/json'}),'audit.json')
  if(op==='scan')opsModal('完整性巡检','jobs/scrub','<p>后台读取已登记的文件、回收站、历史版本、快照和图库原件，逐个核对长度和 SHA-256。不会修改原件。独立 ZIP 请在数据保护中另行校验。</p>','提交巡检')
  if(op==='help')opsModal('巡检范围','','<p>每个存储池内相同对象只核验一次。仅检查任务开始时数据库的引用，不扫描未登记文件或设备。不包含独立 ZIP 和未完成的上传。</p>')
  if(op==='service'){
    const on=state.ops.services[id]
    opsModal((on?'暂停':'恢复')+serviceName[id],'ops/config',field('key',id)+field('value',on?0:1)+'<p>此开关影响所有账号的后续请求，保留服务数据。共享、快照与备份继续可用。</p>','确认')
  }
  if(op==='threshold')opsModal('设置容量预警','ops/config',field('key','threshold')+`<label>卷或配额占用比例<select name="value">${[70,80,85,90,95].map(n=>`<option value="${n}" ${state.ops.threshold===n?'selected':''}>${n}%</option>`).join('')}</select></label>`)
  if(op==='ack'||op==='ups'){
    await api(op==='ack'?'ops/ack':'ops/config',opsForm(op==='ack'?{code:id}:{key:'ups',value:id}))
    await refresh()
  }
  if(op==='check'){
    const c=state.ops.checks.find(x=>x.id==id)
    opsModal('巡检明细 · #'+id,'',`<p>${date(c.ts)} · ${c.verified} / ${c.objects} 个对象校验通过</p>
      <b>逻辑引用</b><p>${Object.entries(c.references).map(([k,v])=>esc(k)+' '+v).join(' · ')||'暂无对象'}</p>
      ${c.unreferenced?'<b>疑似无引用对象</b>'+c.unreferenced.map(r=>'<p>池 #'+r.pool+' · '+(r.count===null?'无法估算':r.count+' 个 · '+size(r.bytes))+'</p>').join('')+'<p>写入中的对象可能被计入。只读估算，不执行清理。</p>':''}
      <b>异常样本 · 最多 25 项</b>${c.issues?table(['池编号','来源','原因'],c.examples.map(e=>`<tr><td>#${e.pool}</td><td>${esc(e.category)} ${e.ref?'#'+e.ref:''}</td><td>${esc(e.reason)}</td></tr>`).join('')):'<p>未发现异常。</p>'}`)
  }
  if(op==='routes'){
    const r=await api('ops/routes')
    opsModal('接口目录 · '+r.routes.length,'',`<input type="search" placeholder="筛选方法或路径" id="opRoute"><a download="openapi.json" href="/api/openapi.json">导出 OpenAPI 索引</a><div class="opsRoutes">${r.routes.map(([method,path])=>`<p><b>${method}</b> ${esc(path)}</p>`).join('')}</div>`)
  }
}
$('dialog').addEventListener('close',()=>{if(!$('dialog').open&&$('dialog .opsModal'))$('dialog').replaceChildren()})


function teamsPanel(){
  return `<section class="opsPanel"><header><h3>用户组</h3>${opsBtn('team',icon('plus')+'新建用户组','outline')}</header>
    <p class="opsText">个人设置优先。多组授权取较高权限，访客最多只读。有效权限变化后相关账号需重新登录。</p>
    ${state.teams.map(t=>`<div class="opsLine"><i>${icon('users')}</i><div><b>${esc(t.name)}</b><p>${t.members.length} 名成员 · ${Object.keys(t.grants).length} 个共享</p></div>
      ${opsBtn('team:'+t.id,'编辑组')}${opsBtn('removeTeam:'+t.id,'移除组','danger')}</div>`).join('')}</section>`
}
function editTeam(id,remove){
  const t=state.teams.find(x=>x.id==id)
  const keys=t?field('gid',t.id)+field('revision',t.revision):''
  if(remove)return opsModal('移除用户组','teams',keys+field('remove',1)+`<p>将移除「${esc(t.name)}」及其组授权。保留用户和文件，重新计算成员权限。</p>`,'确认移除')
  const members=state.users.filter(u=>u.role!=='admin')
  opsModal(t?'编辑用户组':'新建用户组','teams',keys+`<label>组名称<input name="name" maxlength="32" required value="${esc(t?.name||'')}"></label>
    <b>组成员</b><div class="opsMembers">${members.map(u=>`<label><input type="checkbox" name="member" value="${u.id}" ${t?.members.includes(u.id)?'checked':''}>${esc(u.name)} · ${roles[u.role]}</label>`).join('')||'<p>请先创建设备成员或访客账号。</p>'}</div>
    <b>共享授权</b>${state.shares.map(s=>`<label class="opsGrant">${esc(s.name)}<select name="share_${s.id}">${[['none','不授予'],['read','只读'],['write','读写']].map(([k,v])=>`<option value="${k}" ${t?.grants[s.id]===k?'selected':''}>${v}</option>`).join('')}</select></label>`).join('')}
    <p>个人设置覆盖组权限。撤去写权限会清除对应的传输暂存。</p>`,'保存用户组')
}


function planArray(){
  opsModal('阵列容量与故障演练','',`<div class="opArray"><p>仅在浏览器中计算，不读取或改变设备。按最小盘等量参与阵列估算，未扣除文件系统开销。</p>
    <div class="opsHome"><label>布局<select id="opLayout"><option value="10">RAID 10</option><option value="5">RAID 5</option><option value="1">RAID 1</option></select></label>
    <label>盘数<select id="opCount"></select></label></div>
    <div id="opSlots"></div><div id="opEstimate" aria-live="polite"></div></div>`)
  const slots=Array.from({length:8},()=>({tb:4,failed:false}))
  function calculate(){
    const count=+$('#opCount').value, layout=$('#opLayout').value
    const disks=slots.slice(0,count),failed=disks.filter(d=>d.failed).length
    const raw=disks.reduce((n,d)=>n+d.tb,0),min=Math.min(...disks.map(d=>d.tb))
    const usable=min*(layout==='10'?count/2:layout==='5'?count-1:1)
    const lost=layout==='10'?disks.some((d,i)=>i%2===0&&d.failed&&disks[i+1].failed):layout==='5'?failed>1:failed===count
    $('#opEstimate').innerHTML=`<h2>${usable} TB</h2><progress value="${usable}" max="${raw}"></progress>
      <p>理论可用 · 原始 ${raw} TB · 利用率 ${Math.round(100*usable/raw)}%</p>
      ${chip(lost?'模拟不可用':failed?'模拟降级':'模拟正常',lost?'failed':failed?'running':'done')}
      <p>${layout==='10'?'相邻两盘组成镜像对，同一对同时失效会使此布局不可用。':layout==='5'?'按单校验盘容量计算，可容忍一盘失效。':'所有成员保存同一份内容，至少需要一盘在线。'}</p>`
  }
  function draw(){
    $('#opSlots').innerHTML=slots.slice(0,+$('#opCount').value).map((d,i)=>`<div><b>盘 ${i+1}</b><select aria-label="盘 ${i+1} 容量">${[1,2,4,8,12,16].map(n=>`<option value="${n}" ${n===d.tb?'selected':''}>${n} TB</option>`).join('')}</select><label><input type="checkbox" ${d.failed?'checked':''}>模拟失效</label></div>`).join('')
    document.querySelectorAll('#opSlots>div').forEach((el,i)=>{
      el.onchange=()=>{slots[i]={tb:+el.querySelector('select').value,failed:el.querySelector('input').checked};calculate()}
    })
    calculate()
  }
  function layout(){
    const key=$('#opLayout').value
    $('#opCount').innerHTML=(key==='10'?[4,6,8]:key==='5'?[3,4,5,6,7,8]:[2,3,4]).map(n=>`<option>${n}</option>`).join('')
    draw()
  }
  $('#opLayout').onchange=layout
  $('#opCount').onchange=draw
  layout()
}

