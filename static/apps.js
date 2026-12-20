// Local application gallery. Management actions always go through the server.
let appsTab='catalog'
const appGlyphs={
  notes:'<path d="M7 2h10a3 3 0 0 1 3 3v10l-6 6H7a3 3 0 0 1-3-3V5a3 3 0 0 1 3-3Z"/><path d="M14 21v-5a1 1 0 0 1 1-1h5M8 7h8M8 11h5"/>',
  finder:'<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5M7 10q0-3 3-3"/>',
  twins:'<rect x="8" y="8" width="13" height="13" rx="3"/><path d="M15 5a2 2 0 0 0-2-2H6a3 3 0 0 0-3 3v7a2 2 0 0 0 2 2M12 13h5m-5 3h3"/>',
  space:'<path d="M9.5 3a9 9 0 1 0 11.3 11.4H9.5Z"/><path d="M13 2v9h9a9 9 0 0 0-9-9Z"/>',
  check:'<path d="M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M8 11l3 3 5-5"/>',
  recent:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18M8 14h2m4 0h2m-8 3h2"/>'
}
const appIcon=slug=>`<i class="appIcon ${slug}"><svg viewBox="0 0 24 24" aria-hidden="true">${appGlyphs[slug]}</svg></i>`
const appButton=(op,a,title,cls='')=>button('app-'+op+':'+a.slug,title,cls)
const appStatus=a=>a.running?chip('运行中'):chip('已停止','cancelled')
const installed=()=>state.apps.entries.filter(a=>a.installed)
const appTabs=()=>`<div class="switcher">${button('app-catalog','应用目录',appsTab==='catalog'?'selected':'')}${button('app-containers','容器管理 · '+installed().length,appsTab==='containers'?'selected':'')}</div>`
function resourcePanel(){
  const r=state.apps.resources
  const n=installed().filter(a=>a.running).length
  const bar=(name,value,max,unit)=>`<div class="budget"><div><span>${name}</span><b>${value} / ${max} ${unit}</b></div><progress aria-label="${name}" value="${value}" max="${max}"></progress></div>`
  return `<section class="resources">
    <div class="cluster">${icon('apps')}<div><b>${n} 个容器运行中</b><p>模拟资源池 · 停止后释放配额</p></div></div>
    ${bar('CPU',r.cpu/4,r.max_cpu/4,'核')}${bar('内存',r.memory,r.max_memory,'MiB')}
    </section>`
}
function appsPage(){
  const admin=!!state.users
  const top=admin?resourcePanel():'<p>这里只显示运行中且你有权访问的应用。可用操作受账号和应用权限共同限制。</p>'
  if(admin&&appsTab==='containers')return top+containersPage()
  if(!state.apps.entries.length)return top+empty('暂无可用应用','请联系管理员启动应用并授权共享目录')
  return top+`<div class="catalogHeading"><h3>${admin?'内置应用':'我的应用'} · ${state.apps.entries.length}</h3>
    ${admin?'<p>安装仅更改演示状态，不下载镜像或启动系统服务。</p>':''}</div>
    <div class="appGrid">${state.apps.entries.map(a=>{
      const label=a.installed?appStatus(a):a.retained?chip('配置已保留','running'):''
      const actions=!a.installed?appButton('install',a,'安装','outline'):
        (admin?appButton('manage',a,'管理'):'')+(a.running?appButton('open',a,'打开','primary'):appButton('start',a,'启动','outline'))
      return `<section class="appCard" data-slug="${a.slug}">
        <div class="appTitle">${appIcon(a.slug)}<div><h3>${a.name}</h3><p>v${a.version}</p></div>${label}</div>
        <p>${a.description}</p>
        <footer><span>${a.installed?'已授权 '+a.grants.length+' 个目录':a.write?'支持读写':'仅读取'}</span><div>${actions}</div></footer>
      </section>`
    }).join('')}</div>`
}
function containersPage(){
  if(!installed().length)return empty('尚未安装应用','在应用目录中安装应用后，可在这里管理模拟容器。')+button('app-catalog','查看应用目录 →')
  const rows=installed().map(a=>`<tr>
    <td><div class="containerName">${appIcon(a.slug)}<div><b>${a.name}</b><p>v${a.version} · ${a.instance}</p></div></div></td>
    <td>${appStatus(a)}<p>已启动 ${a.starts} 次</p></td>
    <td>${a.cpu/4} 核<p>${a.memory} MiB</p></td>
    <td>${a.grants.length} 个目录</td>
    <td>${a.running?appButton('stop',a,'停止')+appButton('restart',a,'重启'):appButton('start',a,'启动')}${appButton('manage',a,'管理')}</td>
    </tr>`).join('')
  return `<section class="panel"><header><h3>模拟容器</h3>${button('tasks','任务记录 →')}</header>
      ${table(['应用与实例','运行状态','资源配额','授权范围','操作'],rows)}</section>
      <p>运行中的容器按配额预留资源。停止应用不会删除共享文件。</p>`
}

function settingsDialog(a){
  const op=a.installed?'configure':'install'
  const nums=(count,step,current,fmt)=>Array.from({length:count},(_,i)=>{
    const n=(i+1)*step
    return `<option value="${n}" ${current===n?'selected':''}>${fmt(n)}</option>`
  }).join('')
  const directories=state.shares.map(s=>{
    const mode=a.grants.find(v=>v.sid===s.id)?.mode||'none'
    const perms=Object.entries(levels).filter(([k])=>k!=='write'||a.write).map(([k,label])=>
      `<option value="${k}" ${mode===k?'selected':''}>${label}</option>`).join('')
    return `<label><span>${esc(s.name)}</span><select name="grant_${s.id}">${perms}</select></label>`
  }).join('')
  modal((a.installed?'配置':'安装')+' · '+a.name,'apps/'+a.slug+'/'+op,
    (a.installed?field('revision',a.revision):'')+
    `<div class="appConfig"><p>${a.description} ${a.retained?'已载入之前的配额和备注，请重新授权。':''}</p>
    <div class="budgets"><label>CPU 配额<select name="cpu">${nums(8,1,a.cpu,n=>n/4+' 核')}</select></label>
    <label>内存配额<select name="memory">${nums(16,128,a.memory,n=>n+' MiB')}</select></label></div>
    <fieldset><legend>共享目录授权</legend>${directories}</fieldset>
    <p>默认禁止访问。${a.write?'读写允许新建 TXT 文件，不能覆盖已有文件。':'此应用仅读取信息。'} 用户还需拥有对应的目录权限。</p>
    <label>管理员备注<input name="remark" maxlength="80" placeholder="可选" value="${esc(a.remark)}"></label>
    ${a.installed?'':'<label class="checkLine"><input type="checkbox" name="start" value="1" checked> 安装后启动模拟容器</label>'}</div>`,
    a.installed?'保存配置':'确认安装')
}
function manageDialog(a){
  const mounts=a.grants.map(v=>`<li>${esc(share(v.sid).name)} <b>${levels[v.mode]}</b></li>`).join('')
  const version=a.version===state.apps.latest?appButton('rollback',a,'回滚版本'):appButton('upgrade',a,'升级至 '+state.apps.latest)
  modal('管理 · '+a.name,'',`<div class="appDetails">
    <div class="appTitle">${appIcon(a.slug)}<div><b>v${a.version} · ${a.instance}</b><p>${a.cpu/4} 核 · ${a.memory} MiB</p></div>${appStatus(a)}</div>
    <p>${a.started?'启动时间 '+date(a.started):'当前未预留配额'} · 累计启动 ${a.starts} 次</p>
    ${a.remark?'<p>'+esc(a.remark)+'</p>':''}
    <h3>目录授权</h3><ul>${mounts||'<li>尚未授权任何目录</li>'}</ul>
    <div class="controls">${a.running?appButton('stop',a,'停止')+appButton('restart',a,'重启'):appButton('start',a,'启动')}
    ${appButton('configure',a,'调整配置')}${version}${appButton('uninstall',a,'卸载','danger')}</div></div>`)
}
function lifecycleDialog(a,op){
  const dialogs={
    start:['启动',`启动将预留 ${a.cpu/4} 核和 ${a.memory} MiB 模拟资源。`],
    stop:['停止','停止后无法继续通过应用访问文件，已授权目录中的文件会保留。'],
    restart:['重启','重新启动模拟容器，保留当前配额和目录授权。'],
    upgrade:['升级','版本 1.1.0 可导出当前目录的应用结果清单（JSON）。升级会保留配置和授权。'],
    rollback:['回滚','回到 1.0.0 后，将停用结果清单导出。共享文件、资源配额和授权会保留。'],
    uninstall:['卸载','卸载会移除目录授权并释放资源。已写入共享的文件会保留。']
  }
  const [label,info]=dialogs[op]
  const extra=op==='upgrade'?'<label class="checkLine"><input type="checkbox" name="fail" value="1"> 模拟健康检查失败，触发自动回滚</label>':
    op==='uninstall'?'<label>应用配置<select name="keep"><option value="1">保留配额和备注</option><option value="0">清除配额和备注</option></select></label>':''
  modal(label+' · '+a.name,'apps/'+a.slug+'/'+op,field('revision',a.revision)+'<p>'+info+'</p>'+extra,'确认'+label)
}
async function appAction(op,slug){
  if(op==='catalog'||op==='containers'){
    appsTab=op
    await refresh()
    return
  }
  const a=state.apps.entries.find(item=>item.slug===slug)
  if(!a)return
  if(op==='manage')return manageDialog(a)
  if(op==='install'||op==='configure')return settingsDialog(a)
  if(op==='open')return launchTool(a)
  if(op==='grant')return settingsDialog(a)
  return lifecycleDialog(a,op)
}

function launchTool(a){
  if(!a.grants.length){
    modal(a.name,'','<p>请先为应用授权至少一个共享目录。</p>'+appButton('grant',a,'前往配置','outline'))
    return
  }
  const list=a.grants.map(v=>share(v.sid))
  modal(a.name,'',`<div class="tool"><div class="toolBar">
    <select id="toolShare" aria-label="应用目录">${options(list,sid)}</select>
    <span id="toolMode"></span><span id="exportLink"></span>
    </div><div id="toolResult"></div></div>`)
  const select=$('#toolShare')
  let generation=0
  async function load(){
    const seq=++generation
    const shareId=select.value
    const base='apps/'+a.slug+'/shares/'+shareId
    const panel=$('#toolResult')
    panel.textContent='正在读取…'
    $('#toolMode').textContent=''
    $('#exportLink').textContent=''
    try{
      const result=await api(base)
      if(seq!==generation||!select.isConnected||!$('dialog').open)return
      $('#toolMode').innerHTML=chip(levels[result.mode])
      if(result.version===state.apps.latest)$('#exportLink').innerHTML=`<a href="/api/${base}?export=1">导出清单</a>`
      showTool(a,result,base,panel,load)
    }catch(err){panel.textContent=err.message}
  }
  select.onchange=load
  load()
}

function showTool(a,result,base,panel,reload){
  const rows=result.rows
  const noFiles=empty('该目录中暂无符合条件的文件')
  const fileRows=list=>list.length?table(['文件名','大小','更新时间'],list.map(f=>
    `<tr><td title="${esc(f.name)}">${esc(f.name)}</td><td>${size(f.size)}</td><td>${date(f.mtime)}</td></tr>`).join('')):noFiles
  if(a.slug==='notes'){
    panel.innerHTML=(result.mode==='write'?`<div class="compose">
      <label>便签标题<input id="noteName" maxlength="76" placeholder="自动添加 .txt 后缀"></label>
      <label>便签正文<textarea id="noteText" rows="4" maxlength="12000" placeholder="写点什么…"></textarea></label>
      <button type="button" class="primary" id="saveNote">保存到共享</button>
      <p id="noteStatus" role="status"></p></div>`:'<p>当前目录为只读。以下是现有的 TXT 文件。</p>')+
      (rows.length?rows.map(r=>`<details class="notePreview"><summary>${esc(r.name)} · ${size(r.size)}</summary>
        <pre data-note="${r.id}"></pre></details>`).join(''):empty('暂无 TXT 文件'))
    panel.querySelectorAll('details').forEach(item=>item.ontoggle=async()=>{
      const pre=item.querySelector('pre')
      pre.textContent=''
      if(!item.open)return
      pre.textContent='读取中…'
      try{
        const result=await api(base+'/files/'+pre.dataset.note)
        if(item.open)pre.textContent=result.text||'（空文件）'
      }catch(err){pre.textContent=err.message}
    })
    if(result.mode!=='write')return
    const save=$('#saveNote'),status=$('#noteStatus')
    save.onclick=async()=>{
      const data=new FormData()
      data.set('name',$('#noteName').value)
      data.set('content',$('#noteText').value)
      save.disabled=true
      try{
        await api(base,data)
        if(save.isConnected&&$('dialog').open){
          await reload()
          if($('#noteStatus'))$('#noteStatus').textContent='已保存，可在共享文件中下载'
        }
      }catch(err){status.textContent=err.message}
      finally{save.disabled=false}
    }
  }
  if(a.slug==='finder'){
    panel.innerHTML='<input type="search" id="findFiles" placeholder="搜索文件名或扩展名"><div id="matches"></div>'
    const search=$('#findFiles')
    search.oninput=()=>$('#matches').innerHTML=fileRows(rows.filter(r=>r.name.toLowerCase().includes(search.value.trim().toLowerCase())))
    search.oninput()
  }
  if(a.slug==='twins'||a.slug==='recent'){
    const groups=new Map()
    for(const f of rows){
      const key=a.slug==='twins'?f.digest:new Date(f.mtime*1000).toLocaleDateString('zh-CN')
      if(!groups.has(key))groups.set(key,[])
      groups.get(key).push(f)
    }
    panel.innerHTML=Array.from(groups,([key,group],n)=>{
      const label=a.slug==='twins'?'重复组 '+(n+1)+' · 相同内容共 '+size(group.length*group[0].size):key
      return `<h3>${label} · ${group.length} 个文件</h3>${fileRows(group)}`
    }).join('')||empty(a.slug==='twins'?'未发现重复文件':'暂无文件更新')
  }
  if(a.slug==='space'){
    const total=rows.reduce((s,r)=>s+r.size,0)
    panel.innerHTML=rows.length?'<p>逻辑大小共 '+size(total)+'</p>'+table(['类型','文件数','大小','占比'],rows.map(r=>
      `<tr><td>${esc(r.name)}</td><td>${r.count}</td><td>${size(r.size)}</td><td><progress value="${r.size}" max="${total||1}"></progress> ${Math.round(100*r.size/(total||1))}%</td></tr>`).join('')):noFiles
  }
  if(a.slug==='check'){
    panel.innerHTML=rows.length?table(['文件名','大小','内容校验'],rows.map(r=>
      `<tr><td>${esc(r.name)}</td><td>${size(r.size)}</td><td><button type="button" data-check="${r.id}">核对 SHA-256</button></td></tr>`).join('')):noFiles
    panel.querySelectorAll('[data-check]').forEach(b=>b.onclick=async()=>{
      b.disabled=true
      try{
        const result=await api(base+'/files/'+b.dataset.check)
        b.textContent=result.valid?'校验通过':'内容异常'
        b.title=result.sha
        b.classList.toggle('danger',!result.valid)
      }catch(err){b.textContent=err.message}
      finally{b.disabled=false}
    })
  }
}

