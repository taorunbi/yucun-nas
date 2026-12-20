// Gallery data only travels with a gallery request. No photo bytes go into localStorage.
let view='timeline', choosing=false, viewerId=null, transfer=null
const chosen=new Set()
const library=()=>state.gallery
const guest=()=>state.user.role==='guest'
const privateAlbums=()=>library().albums.filter(a=>a.mine)
const currentAlbum=()=>library().albums.find(a=>a.id===view)
const photoById=id=>library().photos.find(p=>p.id===Number(id))
const photoSrc=(id,kind)=>'/api/gallery/photos/'+id+'/'+kind
const albumApi=(id,op)=>'gallery/albums/'+id+'/'+op
const photoBtn=(op,title,cls='')=>button('ph-'+op,title,cls)
const dayLabel=value=>value.replace('-',' 年 ').replace('-',' 月 ')+' 日'

function resetGallery(){
  if(transfer)transfer.pause=true
  transfer=null
  viewerId=null
  changeView('timeline')
}
function changeView(next){
  view=next
  choosing=false
  chosen.clear()
}
function afterGallerySubmit(path,result){
  if(result.album)changeView(result.album)
  if(path.endsWith('/delete'))changeView('albums')
  if(path.endsWith('/add')||path.endsWith('/remove'))changeView(Number(path.split('/')[2]))
  if(path.endsWith('/trash')||path==='gallery/import')changeView('timeline')
}
function galleryButtons(){
  if(guest())return ''
  return photoBtn('new',icon('plus')+'新建相册','outline')+photoBtn('upload',icon('upload')+'备份照片','primary')
}
function displayList(){
  const album=currentAlbum()
  if(album)return album.ids.map(photoById).filter(Boolean)
  return library().photos.filter(p=>p.mine&&(view==='trash'?p.deleted:!p.deleted&&(view!=='favs'||p.favorite)))
}
function albumCards(){
  const items=library().albums.filter(a=>a.mine===(view==='albums'))
  if(!items.length)return empty(view==='albums'?'还没有相册':'暂未收到相册',view==='albums'?'创建相册后，可以从时间线批量添加照片。':'其他账号与你分享的相册会显示在这里。')
  return '<div class="albumGrid">'+items.map(a=>
    `<button class="albumCard" data-action="ph-album:${a.id}">
     <span class="albumCover">${a.ids.length?`<img loading="lazy" alt="" src="${photoSrc(a.ids[0],'thumb')}">`:icon('photos')}</span>
     <b>${esc(a.name)}</b><span>${a.ids.length} 张 · ${a.mine?(a.viewers.length?'已分享给 '+a.viewers.length+' 人':'仅自己可见'):'来自 '+esc(a.creator)}</span></button>`).join('')+'</div>'
}
function tiles(list){
  if(!list.length){
    if(view==='timeline')return `<section class="photoEmpty">${icon('photos')}<h2>备份第一组照片</h2><p>默认仅自己可见。选择图片，或体验内置的风景插画。</p>
      ${photoBtn('upload','选择照片','primary')}${state.demo?photoBtn('samples','导入演示插画','outline'):''}</section>`
    if(currentAlbum()?.mine)return empty('相册内暂无照片','在时间线中选择照片，点击「加入相册」。')+photoBtn('tab:timeline','前往时间线 →')
    return empty(view==='trash'?'照片回收站为空':view==='favs'?'尚未收藏照片':'相册内暂无照片')
  }
  const groups=new Map()
  for(const p of list){
    if(!groups.has(p.taken))groups.set(p.taken,[])
    groups.get(p.taken).push(p)
  }
  return Array.from(groups,([day,photos])=>
    `<div class="photoDate"><h3>${dayLabel(day)}</h3><span>${photos.length} 张</span></div>
    <div class="photoGrid">${photos.map(p=>{
      const selected=chosen.has(p.id), title=p.mine?p.name:'共享照片'
      return `<div class="tile ${selected?'picked':''}">
        <button class="tileOpen" type="button" data-action="ph-${choosing?'pick':'view'}:${p.id}" aria-label="${esc(title)}" ${choosing?'aria-pressed="'+selected+'"':''}>
        <img loading="lazy" src="${photoSrc(p.id,'thumb')}" alt="${esc(title)}">
        ${choosing?'<span class="tick">'+(selected?'✓':'')+'</span>':''}</button>
        ${!choosing&&p.mine&&!p.deleted?`<button type="button" class="heart ${p.favorite?'liked':''}" aria-label="${p.favorite?'取消收藏':'收藏'}" data-action="ph-heart:${p.id}">${icon('heart')}</button>`:''}</div>`
    }).join('')}</div>`).join('')
}
function galleryPage(){
  if(!state.gallery)return ''
  if(guest())view=typeof view==='number'?view:'received'
  if(typeof view==='number'&&!currentAlbum())changeView('received')
  const a=currentAlbum(), own=library().photos.filter(p=>p.mine&&!p.deleted)
  const modes=guest()?{received:'分享给我'}:{timeline:'时间线',favs:'收藏',albums:'我的相册',received:'分享给我',trash:'回收站'}
  const tab=a?(a.mine?'albums':'received'):view
  const tabsHtml=Object.entries(modes).map(([k,v])=>photoBtn('tab:'+k,v,k===tab?'active':'')).join('')
  const list=displayList()
  const albums=['albums','received'].includes(view)
  let right=''
  if(choosing){
    right=`<b>已选 ${chosen.size} 张</b>`+(a?photoBtn('remove','从相册移除','danger'):photoBtn('add','加入相册','primary'))+photoBtn('choose','取消')
  }else{
    if(list.length&&!albums&&view!=='trash'&&(!a||a.mine))right+=photoBtn('choose','多选','outline')
    if(a?.mine)right+=photoBtn('manage:'+a.id,'管理与分享','outline')
    if(view==='timeline'){
      right+=photoBtn('import','导入图库','outline')
      if(own.length)right+='<a href="/api/gallery/export">'+icon('download')+'导出图库</a>'
    }
  }
  const heading=a?esc(a.name):view==='timeline'?'私人图库':modes[view]
  const subtitle=a?(a.mine?(a.viewers.length?'已分享给 '+a.viewers.length+' 人':'仅自己可见'):'来自 '+esc(a.creator)+' · 仅预览'):
    view==='timeline'?own.length+' 张 · '+size(own.reduce((n,p)=>n+p.size,0))+' · 原图仅自己可下载':
    view==='trash'?'移入后退出所有相册，恢复后仅自己可见':''
  return `<div class="galleryNav">${tabsHtml}</div>
    <div class="galleryTitle"><div><h3>${heading}</h3><p>${subtitle}</p></div><div>${right}</div></div>
    ${albums?albumCards():tiles(list)}`
}
function selectionDialog(remove=false){
  if(!chosen.size)throw Error('请先选择照片')
  const list=remove?[currentAlbum()]:privateAlbums()
  if(!list.length){
    modal('加入相册','',`<p>请先新建一个相册，再选择照片。</p>${photoBtn('new','新建相册','outline')}`)
    return
  }
  const op=remove?'remove':'add'
  const fields=Array.from(chosen,id=>field('id',id)).join('')
  modal(remove?'从相册移除':'加入相册',albumApi(list[0].id,op),fields+(remove?
    `<p>将 ${chosen.size} 张照片从此相册移除，原图仍在私人图库。</p>`:
    `<label>为 ${chosen.size} 张照片选择相册<select id="chooseAlbum">${options(list.map(a=>({...a,name:a.name+(a.viewers.length?' · 已分享':' · 私人')})),list[0].id)}</select></label>
     <p>加入已分享的相册后，对方可以查看照片预览。</p>`),'确认')
  if(!remove)$('#chooseAlbum').onchange=e=>$('dialog form').dataset.api=albumApi(e.target.value,op)
}
function manageAlbum(a){
  modal('管理 · '+a.name,albumApi(a.id,'share'),
    `<div class="albumManage">${photoBtn('rename:'+a.id,'重命名','outline')}${photoBtn('delete:'+a.id,'删除相册','danger')}
    <h3>可预览此相册的账号</h3>
    ${a.viewers.map(v=>`<div class="viewerRow">${esc(v.name)} ${photoBtn('revoke:'+v.id,'撤销','danger')}</div>`).join('')||'<p>尚未分享</p>'}
    <label>分享给<input name="username" required maxlength="32" placeholder="输入对方的登录用户名"></label>
    <p>对方可查看此相册中现在和以后加入的照片预览，不能下载原图。已查看的内容无法远程收回。</p></div>`,'确认分享')
}
function photoViewer(id){
  const p=photoById(id)
  if(!p)return
  viewerId=p.id
  const list=displayList(), pos=list.findIndex(x=>x.id===p.id)
  const actions=!p.mine?'':p.deleted?photoBtn('restore:'+id,'恢复到图库','outline'):
    photoBtn('heart:'+id,p.favorite?'取消收藏':'收藏')+photoBtn('single:'+id,'加入相册')+photoBtn('trash:'+id,'移入回收站','danger')
  modal(p.mine?p.name:'共享预览','',`<div class="photoViewer">
    <div class="frame"><img alt="照片预览" src="${photoSrc(id,'preview')}">
    ${list.length>1?'<button aria-label="上一张" data-action="ph-prev" type="button">‹</button><button aria-label="下一张" data-action="ph-next" type="button">›</button>':''}</div>
    <p>${pos+1} / ${list.length}　 ${p.source||'日期'} · ${p.taken}　 ${p.width} × ${p.height}${p.mine?' · '+size(p.size):''}</p>
    <div class="viewerActions">${actions}${p.mine?`<a href="${photoSrc(id,'original')}">${icon('download')}原图</a>`:''}</div></div>`)
  const frame=$('.frame')
  let start
  frame.ontouchstart=e=>{start=e.touches[0].clientX}
  frame.ontouchend=e=>{
    const dx=e.changedTouches[0].clientX-start
    if(Math.abs(dx)>60)stepViewer(dx<0?1:-1)
  }
}
function stepViewer(delta){
  const list=displayList()
  if(!list.length)return
  const pos=list.findIndex(p=>p.id===viewerId)
  photoViewer(list[(pos+delta+list.length)%list.length].id)
}
document.addEventListener('keydown',e=>{
  if(!$('dialog[open] .photoViewer'))return
  if(e.key==='ArrowRight'||e.key==='ArrowLeft')stepViewer(e.key==='ArrowRight'?1:-1)
})
async function photoAction(op,id){
  const a=currentAlbum()
  switch(op){
    case 'tab':changeView(id);await refresh();break
    case 'album':changeView(Number(id));render();break
    case 'new':modal('新建相册','gallery/albums',titleField(''),'创建');break
    case 'rename':modal('重命名相册',albumApi(id,'rename'),titleField(a.name));break
    case 'delete':modal('删除相册',albumApi(id,'delete'),'<p>移除分类和全部分享权限，原图会保留在私人图库。</p>','确认删除');break
    case 'manage':manageAlbum(a);break
    case 'revoke':modal('撤销分享',albumApi(a.id,'revoke'),field('uid',id)+'<p>该账号将不能再通过此相册查看照片。其他相册的授权不变。</p>','确认撤销');break
    case 'choose':choosing=!choosing;chosen.clear();render();break
    case 'pick':
      if(chosen.has(+id))chosen.delete(+id)
      else if(chosen.size<500)chosen.add(+id)
      else throw Error('每次最多选择 500 张照片')
      render();break
    case 'add':selectionDialog();break
    case 'single':chosen.clear();chosen.add(+id);selectionDialog();chosen.clear();break
    case 'remove':selectionDialog(true);break
    case 'view':photoViewer(+id);break
    case 'prev':stepViewer(-1);break
    case 'next':stepViewer(1);break
    case 'heart':{
      const open=!!$('dialog[open] .photoViewer')
      await api('gallery/photos/'+id+'/favorite',new FormData())
      await refresh()
      if(open&&$('dialog[open] .photoViewer')){
        if(displayList().some(p=>p.id===+id))photoViewer(+id)
        else $('dialog').close()
      }
      break
    }
    case 'trash':modal('移入照片回收站','gallery/photos/'+id+'/trash','<p>这张照片会退出所有相册并停止分享，仍占用容量。</p>','确认移入');break
    case 'restore':modal('恢复照片','gallery/photos/'+id+'/restore','<p>仅恢复到私人图库，不自动加入原有相册。</p>','确认恢复');break
    case 'import':modal('导入私人图库','gallery/import',field('uid',state.user.id)+
      '<label>选择屿存导出的照片 ZIP<input type="file" name="file" required accept=".zip"></label><p>仅使用可信的原始图库包。新照片和收藏将导入当前账号，重复照片不变。相册按私人相册新建，不继承分享权限。</p>','校验并导入');break
    case 'upload':backupDialog();break
    case 'samples':backupDialog();await addSamples();break
  }
}


// Keep selected files in this dialog only. The server owns the durable chunk offset.
function backupDialog(){
  modal('照片备份','',`<div class="photoBackup">
    <p>只备份你选中的照片。每张最多 15 MiB，支持静态 JPEG、PNG 和 WebP。</p>
    <label class="photoPicker">${icon('photos')}选择照片，可多选<input id="photoFiles" type="file" accept="image/jpeg,image/png,image/webp" multiple></label>
    <div id="photoProgress" aria-live="polite"></div><div id="photoList"></div>
    <div class="uploadButtons">
    ${state.demo?'<button type="button" id="importSamples" class="outline">导入演示插画</button>':''}
    <button type="button" id="pausePhoto" hidden>暂停</button>
    <button type="button" id="sendPhotos" class="primary" disabled>开始备份</button></div>
    <p class="resumeHint">中断后在本次服务运行期间重新选择相同原件即可续传。暂存最多保留 24 小时，停止演示后清除。</p>
    <button type="button" id="clearPhotoParts">清理未完成的暂存</button></div>`)
  const batch={uid:state.user.id,items:[],busy:false,pause:false}
  transfer=batch
  $('#photoFiles').onchange=e=>setBatch(batch,Array.from(e.target.files))
  $('#sendPhotos').onclick=()=>runBatch(batch)
  $('#pausePhoto').onclick=()=>{batch.pause=true;$('#pausePhoto').textContent='正在暂停…'}
  if($('#importSamples'))$('#importSamples').onclick=addSamples
  $('#clearPhotoParts').onclick=async()=>{
    const label=$('#photoProgress')
    try{
      await api('gallery/uploads/clear',new FormData())
      label.textContent='已清理未完成的上传，已备份照片不受影响。'
    }catch(err){label.textContent=err.message}
  }
}
$('dialog').addEventListener('close',()=>{
  if(!$('dialog').open&&$('dialog').querySelector('.photoViewer,.photoBackup,.albumManage,[data-api="gallery/import"]'))$('dialog').replaceChildren()
  if(!transfer)return
  transfer.pause=true
  transfer=null
  if(page==='photos'&&state?.user)refresh().catch(err=>notify(err.message))
})
function setBatch(batch,files){
  if(transfer!==batch)return
  batch.attempted=false
  batch.pause=false
  batch.items=files.map(file=>({file,offset:0,status:'等待',done:false}))
  drawBatch(batch)
}
function drawBatch(b){
  if(transfer!==b||!$('#photoList'))return
  const done=b.items.filter(i=>i.done).length
  const repeated=b.items.filter(i=>i.status==='已去重').length
  const left=b.items.length-done
  $('#photoProgress').textContent=`完成 ${done} / ${b.items.length} · 已去重 ${repeated} 张`+(b.pause?' · 已暂停':'')
  $('#photoList').innerHTML=b.items.map(i=>`<div class="uploadItem"><div><b>${esc(i.file.name)}</b><span>${esc(i.status)}</span></div>
    <progress max="${i.file.size||1}" value="${i.done?i.file.size:i.offset}"></progress></div>`).join('')
  const send=$('#sendPhotos')
  send.disabled=b.busy||!left
  send.textContent=b.busy?'正在备份…':b.pause?'继续备份':!left?'备份完成':b.attempted?'重试未完成项':'开始备份'
  $('#pausePhoto').hidden=!b.busy
  $('#pausePhoto').textContent=b.pause?'正在暂停…':'暂停'
  $('#photoFiles').disabled=b.busy
  $('#clearPhotoParts').disabled=b.busy
  if($('#importSamples'))$('#importSamples').disabled=b.busy
}
async function addSamples(){
  const b=transfer
  if(!b||b.busy||!state.demo)return
  $('#importSamples').disabled=true
  try{
    const files=await sampleLandscapes()
    if(b!==transfer)return
    setBatch(b,files)
    await runBatch(b)
  }catch(err){if(b===transfer)$('#photoProgress').textContent=err.message}
}
async function sendPhoto(b,item){
  const file=item.file
  if(!file.size||file.size>library().max_size)throw Error('文件为空或超过 15 MiB')
  if(!crypto.subtle)throw Error('请通过本机回环地址或 HTTPS 备份')
  item.status='核对原件'
  drawBatch(b)
  const hash=await crypto.subtle.digest('SHA-256',await file.arrayBuffer())
  const fields=new FormData()
  fields.set('sha',Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join(''))
  fields.set('name',file.name)
  fields.set('size',file.size)
  fields.set('uid',b.uid)
  const day=new Date(file.lastModified)
  if(file.lastModified>0)fields.set('day',[day.getFullYear(),day.getMonth()+1,day.getDate()].map(n=>String(n).padStart(2,'0')).join('-'))
  if(b.pause||transfer!==b)return
  const start=await api('gallery/uploads',fields)
  if(start.status==='duplicate'||start.status==='trash'){
    item.status=start.status==='duplicate'?'已去重':'照片在回收站中'
    item.done=true
    return
  }
  const url='gallery/uploads/'+start.token
  item.offset=start.offset
  while(item.offset<file.size){
    if(b.pause||transfer!==b)return
    const data=new FormData()
    data.set('offset',item.offset)
    data.set('chunk',file.slice(item.offset,item.offset+library().chunk),'part')
    item.status=(start.offset?'续传 ':'上传 ')+Math.floor(100*item.offset/file.size)+'%'
    drawBatch(b)
    item.offset=(await api(url+'/chunk',data)).offset
  }
  if(b.pause||transfer!==b)return
  item.status='校验中'
  drawBatch(b)
  await api(url+'/finish',new FormData())
  item.status='已备份'
  item.done=true
}
async function runBatch(b){
  if(b.busy||b!==transfer)return
  b.busy=true
  b.pause=false
  b.attempted=true
  try{
    for(const item of b.items){
      if(b.pause||transfer!==b)break
      if(item.done)continue
      try{await sendPhoto(b,item)}
      catch(err){item.status=err.message;if(err instanceof TypeError)b.pause=true}
      if(b.pause&&!item.done)item.status='已暂停'
      drawBatch(b)
    }
  }finally{
    b.busy=false
    if(transfer===b){
      drawBatch(b)
      if(b.items.some(i=>i.done)){
        changeView('timeline')
        refresh().catch(err=>notify(err.message))
      }
    }
  }
}
