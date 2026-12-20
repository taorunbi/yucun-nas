const $ = s => document.querySelector(s)
const esc = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const paths = {
  ops:'M2 12h4l3-8 5 16 3-8h5 M12 2a10 10 0 1 1-9 14',
  account:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 21v-2q0-5 8-5t8 5v2',
  organize:'M3 11a9 9 0 1 1 2 7M3 4v7h7M12 7v6l4 2',
  transfers:'M7 20V4m-5 5 5-5 5 5M17 4v16m-5-5 5 5 5-5',
  pause:'M8 5v14M16 5v14',
  play:'M6 4v16l13-8Z',
  check:'M4 12l5 5L20 6',
  assistant:'M10 3L8 9l-6 2 6 2 2 6 2-6 6-2-6-2z M19 2v5 M16.5 4.5h5 M19 16v6 M16 19h6',
  star:'M12 2l3.1 6.4 7 1-5.05 4.9 1.2 7L12 18l-6.25 3.3 1.2-7L1.9 9.4l7-1Z',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  compare:'M3 5h7v14H3z M14 5h7v14h-7z M5.5 9h2m-2 3h2m9-3h2m-2 3h2m-2 3h2',
  photos:'M4 3h16q2 0 2 2v14q0 2-2 2H4q-2 0-2-2V5q0-2 2-2Z M2 17l5-5 4 4 5-6 6 7 M9 8a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  heart:'M12 21L4 13C-3 5 6 0 12 7C18 0 27 5 20 13Z',
  download:'M12 3v13m-5-5 5 5 5-5M3 16v5h18v-5',
  apps:'M12 2l9 5-9 5-9-5z M3 7v10l9 5 9-5V7 M12 12v10 M7.5 4.5l9 5',
  protect:'M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M8 11l3 3 5-5',
  tasks:'M9 4H4v17h16V4h-5M9 2h6v5H9z M8 12l2 2 5-4M8 17h8',
  monitor:'M2 12h5l3-8 4 16 3-8h5',
  clock:'M12 3a9 9 0 1 0 .1 0M12 7v5l4 2',
  network:'M8 3h8v6H8z M3 16h7v5H3z M14 16h7v5h-7z M12 9v4 M6 16v-3h12v3',
  logo:'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5',
  home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  folder:'M2 6q0-2 2-2h6l2 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2z M2 10h20',
  bin:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
  users:'M3 21v-2a6 5 0 0112 0v2 M13 7a4 4 0 11-8 0 4 4 0 018 0M17 4q6 4 0 7M18 15q4 1 3 6',
  log:'M4 3h16v18H4zM8 8h8M8 12h8M8 16h4',
  file:'M5 3h9l5 5v13H5zM14 3v6h5M9 14h6M9 17h4',
  upload:'M12 16V3M6 9l6-6 6 6M3 16v5h18v-5',
  plus:'M4 12h16M12 4v16', out:'M10 4H4v16h6M9 12h12m-5-5 5 5-5 5',
  drive:'M2 13l4-9h12l4 9v7H2zM2 13h20M6 16h1M10 16h1'
}
const icon = k => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[k]}"/></svg>`
const brand = `<strong class="brand"><i>${icon('logo')}</i>屿存 NAS</strong>`
const size = n => {
  let i=0
  while(n>=1024 && i<5){ n/=1024; i++ }
  return Number(n.toFixed(1))+' '+['B','KiB','MiB','GiB','TiB','PiB'][i]
}
const date = t => new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const button = (action,label,cls='') => `<button type="button" class="${cls}" data-action="${action}">${label}</button>`
const roles = {admin:'管理员',member:'成员',guest:'访客'}
const tabs = {home:'系统概览',folder:'共享文件',organize:'版本与整理',transfers:'传输中心',assistant:'文件助手',photos:'照片图库',bin:'回收站',apps:'应用中心',account:'个人中心',ops:'运维中心',drive:'存储管理',protect:'数据保护',tasks:'任务中心',monitor:'系统监控',network:'SMB 共享',users:'账号与权限',log:'操作日志'}
const publicTabs=['home','folder','bin','apps','photos','assistant','transfers','organize','account']
const levels = {none:'禁止访问',read:'只读',write:'读写'}
let state, page=location.pathname==='/mobile'?'photos':'home', sid, timer, hardware, scanning=false
const share = id => state.shares.find(s=>s.id==id)
const writable = () => state.shares.filter(s=>s.mode==='write')
function notify(msg){
  clearTimeout(timer)
  $('#toast').textContent=msg
  $('#toast').hidden=false
  timer=setTimeout(()=>$('#toast').hidden=true,4000)
}
async function api(path,data){
  const response=await fetch('/api/'+path,data?{method:'POST',headers:{'X-NAS':'1'},body:data}:{})
  const result=await response.json().catch(()=>({error:'操作失败，请检查服务状态和文件大小'}))
  if(!response.ok){
    if(response.status===401 && state?.user){ $('dialog').close(); await refresh() }
    throw Object.assign(Error(result.error),{status:response.status})
  }
  return result
}
const eyeIcon = shown => `<svg viewBox="0 0 24 24" aria-hidden="true">
  <path d="M2 12Q6 4 12 4T22 12Q18 20 12 20T2 12Z"/><circle cx="12" cy="12" r="3.4"/>
  ${shown?'':'<path class="eyeSlash" d="M3 3L21 21"/>'}</svg>`
function passwordField(name,label,existing=false){
  const id='pw-'+name
  return `<div class="pwField"><label for="${id}">${label}</label><div>
    <input id="${id}" name="${name}" type="password" required maxlength="128"
      ${name==='old'?'':'minlength="10"'} ${name==='password'?'placeholder="至少 10 个字符"':''}
      autocomplete="${existing?'current-password':'new-password'}">
    <button type="button" data-eye="${label}" aria-controls="${id}" aria-label="显示${label}" title="显示${label}">${eyeIcon(false)}</button>
  </div></div>`
}
function revealPassword(btn,shown){
  const input=btn.previousElementSibling
  input.type=shown?'text':'password'
  btn.title=(shown?'隐藏':'显示')+btn.dataset.eye
  btn.setAttribute('aria-label',btn.title)
  btn.innerHTML=eyeIcon(shown)
}
function maskPasswords(){
  document.querySelectorAll('.pwField input[type=text] + button').forEach(btn=>revealPassword(btn,false))
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)maskPasswords()})
document.addEventListener('submit',maskPasswords,true)
document.addEventListener('click',e=>{
  const btn=e.target.closest('button[data-eye]')
  if(btn)revealPassword(btn,btn.previousElementSibling.type==='password')
})
const accountFields = existing => `<label>用户名<input name="name" required maxlength="32" autocomplete="username" placeholder="输入用户名"></label>
${passwordField('password','密码',existing)}`
function welcome(){
  const setup=state.setup
  return `<main class="welcome"><section><div class="intro">${brand}<img src="/static/device.svg" alt="">
  <b>你的家庭数据中心</b><p>私有存储 · 局域网共享 · 文件恢复</p></div>
  <form data-api="${setup?'setup':'login'}"><small>YUCUN &nbsp; / &nbsp; NAS</small>
  <h1>${setup?'初始化设备':'欢迎回来'}</h1><p>${state.demo?'实习演示 · 使用临时数据和模拟磁盘。请用测试账号与样例文件，正常停止后清除。':setup?'创建首个管理员账号，开始管理你的文件。':'登录屿存 NAS 管理控制台。'}</p>
  ${accountFields(!setup)}<button class="primary">${setup?'创建管理员并进入':'登录'}</button></form></section></main>`
}
const table = (heads,body) => `<div class="scroll"><table><thead><tr>${heads.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${body}</tbody></table></div>`
const empty = (title,desc='') => `<div class="empty">${icon('folder')}<b>${title}</b><p>${desc}</p></div>`
function files(list){
  if(!list.length) return empty(page==='bin'?'回收站为空':'暂无文件',page==='bin'?'移除的文件会保留在这里':'上传文件后就能在这里查看')
  return table(['文件名','所属共享','大小',page==='bin'?'删除时间':'更新时间','操作'],list.map(f=>{
    const s=share(f.sid), edit=s.mode==='write'
    const link=`<a href="/api/download/${f.id}">下载</a>`
    return `<tr><td title="SHA-256 ${f.sha}"><b>${icon('file')}${esc(f.name)}</b></td><td>${esc(s.name)}</td><td>${size(f.size)}</td><td>${date(f.mtime)}</td>
    <td>${f.deleted?(edit?button('restore:'+f.id,'恢复'):'只读'):(page==='folder'&&aiReadable(f)?button('ai-open:'+f.id,'预览'):'')+link+(page!=='home'&&(edit||writable().length)?button('more:'+f.id,'更多'):'')}</td></tr>`
  }).join(''))
}
function content(){
  const {shares,free,total,users,events}=state
  const live=state.files.filter(f=>!f.deleted)
  if(isPaused())return pausedPage()
  if(page==='ops')return opsPage()
  if(page==='account')return accountPage()
  if(page==='photos')return galleryPage()
  if(page==='assistant')return assistantPage()
  if(page==='organize')return libraryPage()
  if(page==='transfers')return transferPage()
  if(page==='apps')return appsPage()
  if(page==='protect')return protectionPage()
  if(page==='tasks')return tasksPage()
  if(page==='monitor')return monitorPage()
  if(page==='drive')return storagePage()
  if(page==='network')return smbPage()
  if(page==='home'){
    const percent=Math.round((total-free)*100/total)
    return homeOps()+alerts()+`<section class="summary"><div><small>${state.demo?'模拟默认卷':'默认存储卷'}</small><h2>${size(free)} 可用</h2>
    <progress value="${total-free}" max="${total}"></progress><p>已使用 ${percent}% &nbsp; · &nbsp; 总容量 ${size(total)}</p></div><img src="/static/device.svg" alt=""></section>
    <div class="stats">${[['folder','共享目录',shares.length],['file','可访问文件',live.length],['bin','回收站',state.files.length-live.length]].map(([k,l,n])=>button(k==='file'?'folder':k,`<i>${icon(k)}</i><span>${l}<b>${n}</b></span>`)).join('')}</div>
    <section><header><h3>最近更新</h3>${button('folder','全部文件 →')}</header>${files(live.slice(0,6))}</section>`
  }
  if(page==='folder')return shares.length?`<section><header><select aria-label="共享目录" id="share">${shares.map(s=>`<option value="${s.id}" ${s.id==sid?'selected':''}>${esc(s.name)} · ${levels[s.mode]}</option>`).join('')}</select><input type="search" placeholder="搜索当前共享" id="search"></header><div id="list">${files(live.filter(f=>f.sid==sid))}</div></section>`:empty('暂无可访问的共享','请联系管理员分配权限')
  if(page==='bin')return '<section>'+files(state.files.filter(f=>f.deleted))+'</section>'
  if(page==='log')return auditToolbar()+'<section id="auditRows">'+table(['时间','账号','操作','对象'],events.map(e=>`<tr><td>${date(e.ts)}</td><td>${esc(e.actor)}</td><td>${esc(e.action)}</td><td>${esc(e.target)}</td></tr>`).join(''))+'</section>'
  return teamsPanel()+`<section><header><h3>设备账号</h3><p>修改权限后，该账号需重新登录</p></header>${table(['用户名','角色','共享访问'],users.map(u=>`<tr><td>${esc(u.name)}</td><td>${roles[u.role]}</td><td>${(u.role==='admin'?'全部读写':button('grant:'+u.id,'管理权限'))+button('op-trace:'+u.id,'权限说明')}</td></tr>`).join(''))}</section>`
}
function render(){
  if(!state.user){page=location.pathname==='/mobile'?'photos':'home';$('#app').innerHTML=welcome();return}
  const {user,users}=state
  if(!users&&!publicTabs.includes(page))page='home'
  if(!share(sid))sid=state.shares[0]?.id
  const actions=isPaused()?'':(page==='ops'?opsButtons():'')+(page==='account'?button('op-password',icon('protect')+'修改密码','outline'):'')+(users&&page==='folder'?button('new',icon('plus')+'新建共享','outline'):'')+
  (page==='photos'?galleryButtons():'')+
  (page==='assistant'?assistantButtons():'')+
  (page==='organize'?libraryButtons():'')+
  (page==='transfers'?transferButtons():'')+
  (page==='folder'&&liveInShare().length?button('tx-archive',icon('download')+'批量下载','outline'):'')+
  (page==='apps'&&users?appTabs():'')+
  (page==='protect'?button('importZip',icon('upload')+'导入备份','outline')+button('capture',icon('plus')+'创建恢复点','primary'):'')+
  (page==='tasks'||page==='monitor'?button(page,'刷新','outline')+button('protect','数据保护','primary'):'')+
  (page==='drive'?button('scan',icon('drive')+'刷新磁盘','outline')+button('pool',icon('plus')+'创建存储池','primary'):'')+
  (page==='network'?button('new',icon('plus')+'新建共享','primary'):'')+
  (page==='users'?button('add',icon('plus')+'新建账号','primary'):'')+
  ((page==='home'&&writable().length)||(page==='folder'&&share(sid)?.mode==='write')?button('upload',icon('upload')+'上传文件','primary'):'')
  const scroll=$('nav')?.scrollLeft||0,top=$('nav')?.scrollTop||0
  $('#app').innerHTML=`<aside>${brand}<nav>${Object.entries(tabs).filter(([k])=>users||publicTabs.includes(k)).map(([k,v])=>navGroup(k)+button(k,icon(k)+v,k===page?'active':'')).join('')}</nav>
  <footer><div><b>${esc(user.name)}</b><p>${roles[user.role]}</p></div>${button('logout',icon('out')+'退出')}</footer></aside>
  <main class="desk"><header><div><small>● &nbsp; ${state.demo?'实习演示 · 临时数据':'服务在线'}</small><h1>${tabs[page]}</h1></div><div>${actions}</div></header>${content()}</main>`
  $('nav').scrollLeft=scroll
  $('nav').scrollTop=top
}
let revision=0
async function refresh(){
  const version=++revision
  const query={users:'users',account:'account',ops:'ops',home:'ops',organize:'organize',photos:'gallery',assistant:'assistant',transfers:'transfers'}[page]
  const next=await api(query?'state?'+query+'=1':'state')
  if(version!==revision)return
  if(!next.user||next.user.id!==state?.user?.id||next.user.revision!==state?.user?.revision){
    if($('dialog .opsModal')){$('dialog').close();$('dialog').replaceChildren()}
    resetGallery()
    resetAssistant()
    resetTransfers()
    resetLibrary()
  }
  state=next
  if(page==='transfers'&&state.transfers)restoreTransfers()
  render()
}
function modal(title,path,fields,label='保存'){
  $('dialog').innerHTML=`<form data-api="${path}"><header><h3>${esc(title)}</h3>${button('close','关闭')}</header>${fields}${path?`<button class="primary">${label}</button>`:''}</form>`
  $('dialog').showModal()
}
const options = (list,selection) => list.map(s=>`<option value="${s.id}" ${s.id==selection?'selected':''}>${esc(s.name)}</option>`).join('')
const target = list => `<label>目标共享<select required name="sid">${options(list,sid)}</select></label>`
const titleField = val => `<label>名称<input required name="name" value="${esc(val)}"></label>`
document.addEventListener('click',async e=>{
  const action=e.target.closest('button')?.dataset.action
  if(!action)return
  const [k,id]=action.split(':')
  try{
    if(tabs[k]){if(page==='assistant')resetAssistant();if(page==='transfers')pauseTransfers();page=k;await refresh();if(page==='drive'&&state.users)await scan();return}
    if(k.startsWith('rc-')){await recoveryAction(k.slice(3),id);return}
    if(k.startsWith('lib-')){await libraryAction(k.slice(4),id);return}
    if(k.startsWith('op-')){await opsAction(k.slice(3),id);return}
    if(k.startsWith('tx-')){await transferAction(k.slice(3),id);return}
    if(k.startsWith('ai-')){await assistantAction(k.slice(3),id);return}
    if(k.startsWith('ph-')){await photoAction(k.slice(3),id);return}
    if(k.startsWith('app-')){await appAction(k.slice(4),id);return}
    if(['capture','importZip','plan','recover','removePoint','checkZip','cancelJob'].includes(k)){
      await protectionAction(k,id);return
    }
    if(k==='scan'){await refresh();if(state.users)await scan();return}
    if(k==='pool')poolDialog()
    if(k==='simulate'){
      const d=state.simulation.find(d=>d.device===id)
      modal((d.online?'模拟掉盘 · ':'模拟接入 · ')+id,'simulation/'+id,`<input type="hidden" name="online" value="${d.online?0:1}"><p>仅更改演示状态，不会操作真实硬件。</p>`,'确认')
    }
    if(k==='quota'){
      const pool=state.pools.find(p=>p.id==id)
      modal('调整配额 · '+pool.name,'pools/'+id+'/quota',quotaField(pool.quota))
    }
    if(k==='smb'){
      const s=share(id)
      modal(s.smb?'关闭 SMB 发布':'允许 SMB 发布','shares/'+id+'/smb',`<input type="hidden" name="enabled" value="${s.smb?0:1}"><p>${esc(s.name)} · ${s.smb?'网关将拒绝后续访问。':'网关运行时，已映射的账号将按 Web 权限访问此共享。'}</p>`,'确认')
    }
    if(k==='preview'){
      const user=state.users.find(u=>u.id==id)
      const result=await api('smb/preview/'+id)
      modal('权限预览 · '+user.name,'',result.shares.length?table(['网关可见目录','权限'],result.shares.map(s=>`<tr><td>${esc(s.name)}</td><td>${levels[s.status]||'离线'}</td></tr>`).join('')):'<p>没有已发布且获授权的目录</p>')
    }
    const f=state.files.find(f=>f.id==id)
    const others=writable().filter(s=>s.id!==f?.sid)
    const path='files/'+id+'/'
    if(k==='close')$('dialog').close()
    if(k==='logout'){pauseTransfers();await api(k,new FormData()); await refresh()}
    if(k==='upload')modal('上传文件',k,target(writable())+`<label>选择一个或多个文件<input type="file" name="file" multiple required></label><p>多文件或演示模式下的大文件将转到传输中心，单份最多 64 MiB。同名文件自动保留两份。</p>`,'开始上传')
    if(k==='new')modal('新建共享','shares',titleField('')+`<label>存储池<select name="pool" required>${options(state.pools.filter(p=>p.online),id||1)}</select></label>`)
    if(k==='add')modal('新建账号','users',accountFields(false)+'<label>角色<select name="role"><option value="member">成员</option><option value="guest">访客</option></select></label>')
    if(k==='grant'){
      const u=state.users.find(u=>u.id==id)
      modal('共享权限 · '+u.name,'access',`<input type="hidden" name="uid" value="${id}"><label>共享目录<select name="sid" id="grant">${options(state.shares,sid)}</select></label><label>访问级别<select name="mode"><option value="inherit">继承用户组</option>${Object.entries(levels).filter(([l])=>l!=='write'||u.role==='member').map(([l,n])=>`<option value="${l}">${n}</option>`).join('')}</select></label>`)
      const update=()=> $('[name=mode]').value=state.direct.find(a=>a.uid==id&&a.sid==$('#grant').value)?.mode||'inherit'
      $('#grant').onchange=update;update()
    }
    if(k==='more'){
      const edit=share(f.sid).mode==='write'
      modal(f.name,'',`<p>SHA-256 &nbsp; ${f.sha}</p>`+button('lib-open:'+id,'版本记录')+(edit?button('op-deliver:'+id,'限时交付')+button('rename:'+id,'重命名')+button('trash:'+id,'移至回收站'):'')+(others.length?button('copy:'+id,'复制到')+(edit?button('move:'+id,'移动到'):''):''))
    }
    if(k==='rename')modal('重命名',path+k,titleField(f.name))
    if(k==='trash'||k==='restore')modal(k==='trash'?'移至回收站？':'恢复到原共享？',path+k,'<p>'+esc(f.name)+'</p>','确认')
    if(k==='move'||k==='copy')modal(k==='move'?'移动文件':'复制文件',path+k,target(others))
  }catch(err){notify(err.message)}
})
document.addEventListener('change',e=>{if(e.target.id==='share'){sid=e.target.value;render()}})
document.addEventListener('input',e=>{
  if(e.target.id==='search')$('#list').innerHTML=files(state.files.filter(f=>!f.deleted&&f.sid==sid&&f.name.toLowerCase().includes(e.target.value.toLowerCase())))
})
document.addEventListener('submit',async e=>{
  e.preventDefault()
  const form=e.target, data=new FormData(form), path=form.dataset.api
  if(form.id==='aiForm'){await aiSubmit(form);return}
  if(path==='upload'&&(data.getAll('file').length>1||(state.demo&&data.get('file').size>=16*1024*1024-4096))){
    try{await transferFromDialog(data)}catch(err){notify(err.message)}
    return
  }
  if(path==='pools'&&state.demo)data.set('volume',data.has('disk')?'simulation':'local')
  if(!path)return
  const submit=form.querySelector('.primary')
  submit.disabled=true
  submit.textContent='处理中…'
  try{
    const result=await api(path,data)
    if(path.startsWith('gallery/'))afterGallerySubmit(path,result)
    if(result.job)page='tasks'
    if(path==='tickets')page='account'
    if(path==='upload'){sid=data.get('sid');page='folder'}
    if(path==='shares'){sid=null;page='folder'}
    $('dialog').close()
    await refresh()
    if(path==='shares'){sid=state.shares.at(-1).id;render()}
    notify(result.message||(result.job?'任务 #'+result.job+' 已提交':'操作成功'))
  }catch(err){submit.disabled=false;submit.textContent='重试';let warning=form.querySelector('[role=alert]');if(!warning){warning=document.createElement('p');warning.role='alert';form.append(warning)}warning.textContent=err.message}
})
document.addEventListener('DOMContentLoaded',()=>refresh().catch(err=>notify(err.message)))



function alerts(){
  if(!state.pools)return ''
  const warnings=state.pools.flatMap(p=>{
    if(!p.online)return [p.name+(p.members?' 离线，请重新接入模拟盘':' 离线，请检查挂载点')]
    if(p.degraded)return [p.name+' 模拟镜像已降级，剩余一块在线磁盘']
    if(p.free<p.total*.1)return [p.name+' 所在卷可用空间不足 10%']
    if(p.quota&&p.used>=.9*p.quota)return [p.name+' 已使用至少 90% 的配额']
    return []
  })
  return warnings.map(w=>`<p class="notice">${esc(w)}</p>`).join('')
}
function quotaField(bytes){
  return `<label>配额（MiB，0 表示不限）<input type="number" required min="0" max="999999999" name="quota" value="${bytes/1048576}"></label>`
}
async function scan(){
  if(scanning)return
  scanning=true
  hardware=null
  render()
  try{hardware=await api('disks')}
  catch(err){hardware={error:err.message}}
  finally{scanning=false;if(page==='drive'&&state.users)render()}
}
function devices(){
  if(state.demo)return table(['盘位','容量','所属存储池','状态','操作'],state.simulation.map(d=>
    `<tr><td><b>${d.device}</b></td><td>64 MiB</td><td>${esc(state.pools.find(p=>p.id===d.pid)?.name||'空闲')}</td><td class="${d.online?'':'warn'}">${d.online?'在线':'离线'}</td><td>${button('simulate:'+d.device,d.online?'模拟掉盘':'重新接入')}</td></tr>`).join(''))
  if(!hardware)return '<p class="note">正在读取磁盘信息…</p>'
  if(hardware.error)return '<p class="notice">'+esc(hardware.error)+'</p>'
  const {disks,arrays}=hardware
  const diskTable=disks.length?table(['设备','型号','容量','系统状态','挂载点'],disks.map(d=>
    `<tr><td>${esc(d.device)}</td><td>${esc(d.model)}</td><td>${size(d.size)}</td><td>${esc(d.status)}</td><td>${esc(d.mounts.join(' · ')||'—')}</td></tr>`).join('')):empty('未发现物理磁盘')
  return diskTable+(arrays.length?`<header><h3>Linux 软件 RAID</h3></header>`+table(['设备','类型','状态','缺失盘数','同步任务','进度'], arrays.map(a=>
    `<tr><td>${esc(a.device)}</td><td>${esc(a.level)}</td><td>${esc(a.state)}</td><td class="${Number(a.degraded)>0?'warn':''}">${esc(a.degraded)}</td><td>${esc(a.action)}</td><td>${esc(a.progress)}</td></tr>`).join('')):'')
}
function storagePage(){
  const cards=state.pools.map(p=>{
    const names=state.shares.filter(s=>s.pool===p.id).map(s=>s.name)
    const source=p.members?(p.members.length===2?'RAID 1 模拟':'单盘模拟')+' · '+p.members.map(d=>d.device).join(' + '):p.volume==='local'?'默认卷':esc(p.volume)
    return `<section class="pool"><header><h3>${icon('drive')} ${esc(p.name)}</h3><small class="${p.online&&!p.degraded?'':'warn'}">${p.degraded?'降级':p.online?'在线':'离线'}</small></header>
    <div><b>${size(p.used)}</b> / ${p.quota?size(p.quota):'不限配额'}
    ${p.quota?`<progress value="${p.used}" max="${p.quota}"></progress>`:''}
    <p>${source}${p.online?' · 剩余 '+size(p.free)+' / '+size(p.total):' · 无法读取容量'}</p>
    <p>共享 · ${esc(names.join('、')||'暂无')}</p></div>
    <footer>${button('quota:'+p.id,'调整配额')}${p.online?button('new:'+p.id,'新建共享'):''}</footer></section>`
  }).join('')
  return alerts()+`<p>配额按逻辑大小计算，包含回收站。同一卷上的存储池共用可用空间。</p>
    <div class="poolGrid">${cards}</div>
    <section><header><h3>${state.demo?'模拟磁盘':'物理磁盘'}</h3><p>${state.demo?'仅模拟可用性和容量，无真实冗余':'只读检测 · 系统报告状态'}</p>${button('op-array','阵列容量演练','outline')}</header>${devices()}</section>`
}
function smbPage(){
  return `<section class="smb"><header><h3>${icon('network')} Samba 文件网关</h3><small class="${state.gateway?'':'warn'}">${state.demo?'仅演示设置 · 不启动网络共享':state.gateway?'检测到挂载点':'未检测到网关挂载'}</small></header>
    <p>发布开关控制目录可见性。需在 Debian 上部署网关、配置 Samba 并绑定账号后才能连接。</p>
    <p>Windows <code>\\\\${esc(location.hostname)}\\Yucun</code> &nbsp; macOS <code>smb://${esc(location.hostname)}/Yucun</code></p>
    <p>本地预览或通过隧道访问时，请将主机名替换为 NAS 的局域网地址。</p></section>
    <section><header><h3>共享目录</h3><p>默认关闭 · 沿用账号访问权限</p></header>
    ${table(['目录','存储池','允许发布','操作'],state.shares.map(s=>`<tr><td>${esc(s.name)}</td><td>${esc(state.pools.find(p=>p.id===s.pool).name)}</td><td>${s.smb?'是':'否'}</td><td>${button('smb:'+s.id,s.smb?'关闭':'允许发布')}</td></tr>`).join(''))}</section>
    <section><header><h3>账号映射</h3><p>以下为预期的系统用户名，需在服务器上单独开通</p></header>
    ${table(['Web 账号','角色','Samba 用户名','访问检查'],state.users.map(u=>`<tr><td>${esc(u.name)}</td><td>${roles[u.role]}</td><td>yc${u.id}</td><td>${button('preview:'+u.id,'权限预览')}</td></tr>`).join(''))}</section>`
}
function poolDialog(){
  const source=state.demo?
    `<fieldset><legend>模拟盘位</legend>${state.simulation.map(d=>`<label><input type="checkbox" name="disk" value="${d.device}" ${d.pid||!d.online?'disabled':''}> ${d.device} · ${d.pid?'已分配':d.online?'64 MiB':'离线'}</label>`).join('')}</fieldset>
    <p>不选则使用默认卷。选一块模拟单盘，选两块模拟 RAID 1，容量均为 64 MiB。模拟镜像只存一份数据。</p>`:
    `<label>存储卷<select name="volume">${state.volumes.map(v=>`<option value="${esc(v)}">${v==='local'?'默认卷':esc(v)}</option>`).join('')}</select></label><p>在已有卷内创建目录，不会格式化磁盘或预留空间。</p>`
  modal('创建存储池','pools',titleField('')+source+quotaField(0),'创建')
}
