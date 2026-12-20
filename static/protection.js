const jobNames={drill:'恢复演练',snapshot:'创建快照',backup:'创建备份',restore:'恢复文件',verify:'校验备份',application:'应用管理',scrub:'完整性巡检'}
const statusNames={queued:'等待中',running:'执行中',failed:'失败',done:'已完成',cancelled:'已取消'}
const periods={0:'关闭',10:'每 10 秒（演示）',60:'每分钟',3600:'每小时',86400:'每天'}
const pending=j=>['queued','running'].includes(j.status)
const stamp=t=>date(t).split(' ').pop()
const field=(key,value)=>`<input type="hidden" name="${key}" value="${value}">`
const chip=(text,kind='done')=>`<span class="chip ${kind}">${esc(text)}</span>`
const metrics=items=>`<div class="stats">${items.map(([key,label,n,to])=>button(to,`<i>${icon(key)}</i><span>${label}<b>${n}</b></span>`)).join('')}</div>`

function protectionPage(){
  const {plans,points,jobs}=state.protection
  const backups=points.filter(p=>p.kind==='backup')
  const plansTable=plans.length?table(['共享','执行周期','自动保留','下次执行','操作'],plans.map(p=>
    `<tr><td>${esc(share(p.sid)?.name)}</td><td>${periods[p.period]}</td><td>最近 ${p.keep} 份</td><td>${date(p.due)}</td><td>${button('plan:'+p.sid,'调整')}</td></tr>`).join('')):
    '<p class="note">尚未设置计划。启用后，服务运行期间将自动记录指定共享的文件版本。</p>'
  const listing=points.length?table(['恢复点','来源共享','创建时间','文件与大小','操作'],points.map(p=>
    `<tr><td>${p.kind==='backup'?chip('备份包','running'):chip(p.auto?'定时快照':'手动快照')} #${p.id}<p>${pointStatus(p)}</p></td>
    <td>${esc(p.source)}</td><td>${date(p.created)}</td><td>${p.count} 个 · ${size(p.bytes)}</td>
    <td>${button('rc-compare:'+p.id,'对比与多选')}${button('rc-drill:'+p.id,'演练')}${button('recover:'+p.id,'恢复')}${p.kind==='backup'?button('checkZip:'+p.id,'校验')+`<a href="/api/points/${p.id}/download">下载</a>`:''}${button('rc-lock:'+p.id,p.locked?'解锁':'锁定')}${p.locked?'':button('removePoint:'+p.id,'移除','danger')}</td></tr>`).join('')):
    empty('还没有恢复点','先上传样例文件，再创建快照或备份包')
  return `<section class="protectionIntro"><i>${icon('protect')}</i><div><h3>保护共享文件</h3><p>快照依赖源存储池。备份包包含文件副本，可下载后跨会话导入。${state.demo?'停止演示前请下载需要保留的备份包。':''}</p></div></section>
    ${recoveryOverview(points)}
    ${metrics([['clock','文件快照',points.length-backups.length,'protect'],['drive','备份包',backups.length,'protect'],['tasks','进行中的任务',jobs.filter(pending).length,'tasks']])}
    <section class="panel"><header><h3>定时快照</h3>${button('plan',icon('clock')+'设置计划')}</header>${plansTable}</section>
    <section class="panel"><header><h3>恢复点</h3><p>备份数据 ${size(backups.reduce((n,p)=>n+p.bytes,0))}${state.demo?' / 384 MiB':''}</p></header>${listing}</section>`
}
function tasksPage(){
  const {jobs}=state.protection
  const counts=metrics([['clock','排队与执行',jobs.filter(pending).length,'tasks'],['protect','已完成',jobs.filter(j=>j.status==='done').length,'tasks'],['log','失败',jobs.filter(j=>j.status==='failed').length,'tasks']])
  const listing=jobs.length?table(['任务','对象','提交时间','状态','进度与结果'],jobs.map(j=>{
    const progress=j.status==='running'&&j.total?`<progress value="${j.done}" max="${j.total}"></progress> ${j.done}/${j.total}`:''
    return `<tr><td><b>#${j.id} &nbsp; ${jobNames[j.op]}</b><p>${esc(j.actor)}</p></td><td>${esc(j.source)}${j.target?' → '+esc(j.target):''}</td>
    <td>${date(j.created)}</td><td>${chip(statusNames[j.status],j.status)}</td>
    <td class="detail">${progress||esc(j.detail)} ${j.status==='queued'?button('cancelJob:'+j.id,'取消'):''}</td></tr>`
  }).join('')):empty('暂无任务','在这里查看数据保护和应用管理的执行结果')
  return counts+`<section class="panel"><header><h3>最近 100 项任务</h3><p>按提交时间排序 · 自动刷新</p></header>${listing}</section>`
}
function monitorPage(){
  const {activity,points,jobs,sampled}=state.protection
  const latest=points.find(p=>p.kind==='backup')
  const failures=jobs.filter(j=>j.status==='failed')
  const healthy=state.pools.filter(p=>p.online&&!p.degraded).length
  const top=Math.max(...activity,1)
  const bars=activity.map((n,i)=>{
    const height=90*n/top
    return `<g><rect x="${i*62+15}" width="32" y="${112-height}" height="${height||2}" rx="3"/>
    <text x="${i*62+31}" y="${102-height}">${n}</text>
    <text x="${i*62+31}" y="137">${i===9?'当前':stamp(sampled-(9-i)*60).slice(0,5)}</text></g>`
  }).join('')
  const pools=table(['存储池','状态','逻辑占用','配额使用率','所在卷剩余'],state.pools.map(p=>
    `<tr><td>${esc(p.name)}</td><td>${!p.online?chip('离线','failed'):p.degraded?chip('降级','queued'):chip('在线')}</td>
    <td>${size(p.used)}</td><td>${p.quota?`<progress max="${p.quota}" value="${p.used}"></progress> ${Math.round(p.used*100/p.quota)}%`:'未设配额'}</td><td>${p.online?size(p.free):'—'}</td></tr>`).join(''))
  return `<p>采样于 ${stamp(sampled)} · 仅统计 NAS 应用内活动，${state.demo?'磁盘状态与容量为模拟数据':'容量来自已配置的卷'}</p>`+
    metrics([['drive','正常存储池',healthy+' / '+state.pools.length,'drive'],['file','在线目录中的文件',state.files.filter(f=>!f.deleted&&state.pools.some(p=>p.id===share(f.sid)?.pool&&p.online)).length,'folder'],['tasks','等待与执行',jobs.filter(pending).length,'tasks']])+
    alerts()+resourcePanel()+`<div class="monitorGrid"><section class="panel"><header><h3>近 10 分钟操作趋势</h3><p>每分钟审计事件</p></header>
    <svg class="activity" viewBox="0 0 620 148" role="img" aria-label="每分钟操作次数 ${activity.join(',')}">${bars}</svg></section>
    <section class="panel"><header><h3>保护状态</h3></header><div class="note"><p>最近创建或导入的备份</p><b>${latest?date(latest.created):'暂无备份包'}</b><p>最近 100 项任务中有 ${failures.length} 项失败</p>
    ${failures.length?button('tasks','查看失败记录 →'):button('protect','管理恢复点 →')}</div></section></div>
    <section class="panel"><header><h3>存储池状态</h3>${button('drive','存储管理 →')}</header>${pools}</section>`
}
async function protectionAction(k,id){
  const {plans,points}=state.protection
  const p=points.find(r=>r.id==id)
  if(k==='plan'){
    modal('定时快照','plan',`<label>保护共享<select name="sid" id="planShare">${options(state.shares,id||sid)}</select></label>
      <label>执行周期<select name="period">${Object.entries(periods).filter(([v])=>v!=='10'||state.demo).map(([v,t])=>`<option value="${v}">${t}</option>`).join('')}</select></label>
      <label>保留最近几份自动快照<select name="keep"><option>3</option><option>7</option><option>14</option></select></label>
      <p>成功创建新快照后清理超出保留数量的自动快照。锁定的快照不占保留名额。手动快照不受影响。</p>`)
    const update=()=>{
      const plan=plans.find(r=>r.sid==$('#planShare').value)
      $('[name=period]').value=plan?.period??(state.demo?10:3600)
      $('[name=keep]').value=plan?.keep??3
    }
    $('#planShare').onchange=update;update()
  }
  if(k==='capture'){
    modal('创建恢复点','jobs/snapshot',`<label>来源共享<select name="sid">${options(state.shares,sid)}</select></label>
      <label>保护方式<select id="kind"><option value="snapshot">快照 · 记录当前版本</option><option value="backup">备份包 · 复制并校验文件</option></select></label>
      <p>仅包含当前共享中未删除的文件。单份备份最多 128 MiB、2000 个文件。</p>`,'提交任务')
    $('#kind').onchange=e=>$('dialog form').dataset.api='jobs/'+e.target.value
  }
  if(k==='importZip')modal('导入备份','import','<label>选择屿存备份包<input type="file" name="file" accept=".zip" required></label><p>只导入可信的原始备份。校验后将加入恢复点列表，不会覆盖当前文件。</p>','校验并导入')
  if(k==='checkZip')modal('校验备份 #'+id,'jobs/verify',field('point',id)+'<p>逐个核对文件内容、大小和 SHA-256 校验值。</p>','开始校验')
  if(k==='cancelJob')modal('取消任务 #'+id,'cancel/'+id,'<p>仅可取消尚未开始的任务。</p>','确认取消')
  if(k==='removePoint')modal('移除恢复点 #'+id,'remove/'+id,`<p>永久移除 ${esc(p.source)} 的此份${p.kind==='backup'?'备份包':'快照'}。不影响共享中的现有文件。</p>`,'确认移除')
  if(k==='recover'){
    const data=await api('points/'+id)
    modal('恢复文件 · #'+id,'jobs/restore',field('point',id)+
      `<label>选择版本<select name="selection"><option value="">全部文件（${data.files.length}）</option>${data.files.map((i,n)=>`<option value="${n}">${esc(i.name)} · ${size(i.size)}</option>`).join('')}</select></label>
       <label>目标存储池<select required name="pool">${options(state.pools.filter(p=>p.online),1)}</select></label>
       <label>新共享名称<input required name="name" value="恢复-${id}-${Math.floor(Date.now()/1000)}"></label>
       <p>恢复到新的私有共享，仅管理员可见，默认关闭 SMB。原目录保持不变。</p>`,'开始恢复')
  }
}

let polling=false
setInterval(async()=>{
  if(polling||document.hidden||$('dialog').open||!state?.users||!['monitor','tasks','protect'].includes(page))return
  polling=true
  const original=page, version=revision
  try{
    const next=await api('state')
    if(original===page&&revision===version&&!$('dialog').open){
      const changed=JSON.stringify([state.protection.jobs,state.protection.points,state.protection.plans])!==JSON.stringify([next.protection?.jobs,next.protection?.points,next.protection?.plans])
      if(!next.users||changed||page==='monitor'){state=next;render()}
    }
  }catch(err){notify(err.message)}
  finally{polling=false}
},2000)

