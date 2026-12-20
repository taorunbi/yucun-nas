// Synthetic upload fixtures: draw original travel postcards entirely in the browser.
async function sampleLandscapes(){
  const samples=[]
  const titles=['晴日雪峰','海角灯塔','远山如黛','漫游沙丘','林间晨雾','日落航线','星河雪夜','山野来信','云上旅行','暮色湖畔']
  const themes=[
    ['#438bb6','#d6eff0','#ffdf9a','#92b5c6','#44788b','#214459','#0c343f'],
    ['#5fb3d5','#ffe6ce','#fff1bd','#aebfc0','#418eaa','#276381','#143e50'],
    ['#64b9b2','#fff0c9','#fff6da','#9bcabe','#448b82','#206463','#153c3e'],
    ['#9381a3','#ffda9e','#fff1b3','#f5b071','#e58b52','#b5533b','#67333b'],
    ['#9abdb8','#f3eccb','#fff9d7','#adc5a4','#578879','#356859','#163d39'],
    ['#b47086','#ffc58d','#fff6bc','#d78070','#c26161','#804763','#412e4b'],
    ['#14294c','#588eaa','#fff3d1','#779cb5','#345778','#1d355b','#0d1d37'],
    ['#76b6d8','#ffe3af','#fff8d7','#a5afad','#628b72','#3e6855','#254646'],
    ['#bd8e8c','#ffdaa5','#fffbd8','#d7a77e','#b97355','#844558','#49334a'],
    ['#695c9c','#ffad9a','#ffebac','#c5818a','#92607c','#443e67','#202343']
  ]
  const w=960,h=720
  const canvas=document.createElement('canvas')
  canvas.width=w
  canvas.height=h
  const c=canvas.getContext('2d')
  let seed=12
  const rnd=()=>((seed=Math.imul(1664525,seed)+1013904223>>>0)/4294967296)
  function fill(color,x,y,width,height){c.fillStyle=color;c.fillRect(x,y,width,height)}
  function disk(color,x,y,r){c.fillStyle=color;c.beginPath();c.arc(x,y,r,0,2*Math.PI);c.fill()}
  function poly(color,points){
    c.fillStyle=color;c.beginPath()
    for(const [x,y] of points)c.lineTo(x,y)
    c.closePath();c.fill()
  }
  function gradient(top,bottom,y,end){
    const g=c.createLinearGradient(0,y,0,end)
    g.addColorStop(0,top);g.addColorStop(1,bottom)
    return g
  }
  function pine(color,x,y,s){
    fill(color,x-s*.018,y-s,s*.036,s)
    for(let j=0;j<6;j++){
      const d=s*(.07+.026*j),base=y-s*(.72-.13*j)
      poly(color,[[x-d,base],[x,base-s*.36],[x+d,base]])
    }
  }
  function balloon(x,y,r,color){
    disk(color,x,y,r)
    poly(color,[[x-r*.85,y+r*.49],[x+r*.85,y+r*.49],[x+r*.21,y+r*1.4],[x-r*.21,y+r*1.4]])
    c.fillStyle='#ffe5b1';c.beginPath();c.ellipse(x,y,r*.4,r,0,0,Math.PI*2);c.fill()
    poly('#ffe5b1',[[x-r*.36,y+r*.45],[x+r*.36,y+r*.45],[x+r*.11,y+r*1.4],[x-r*.11,y+r*1.4]])
    fill('#503745',x-r*.15,y+r*1.52,r*.3,r*.23)
  }
  for(let i=0;i<titles.length;i++){
    const [sky,haze,sun,far,mid,near,dark]=themes[i]
    const desert=i===3||i===8
    const ocean=i===1||i===5
    const snow=i===0||i===6||i===7
    const water=![2,3,4,7,8].includes(i)
    const sx=[716,300,660,674,410,586,308,722,320,540][i]
    const sy=[178,268,182,202,239,373,160,229,260,310][i]
    fill(gradient(sky,haze,0,460),0,0,w,h)
    if(i===6)for(let j=0;j<280;j++)disk('#ffffffbc',rnd()*w,rnd()*394,rnd()*1.8)
    disk(sun,sx,sy,i===6?38:78)
    if(i===6)disk(sky,sx-17,sy-13,36)
    for(let j=0;j<26;j++)fill('#fff9ec22',rnd()*w,rnd()*280+113,rnd()*186+20,rnd()*4+1)
    for(let j=0;j<4;j++){
      const phase=rnd()*7
      const line=x=> (ocean?368:274)+j*(water?47:96)+
        Math.sin(x/146+phase)*(ocean?13:47)+Math.cos(x/67+phase)*(desert?3:10)+
        Math.sin(x/322+phase*2)*(ocean?15:56)
      const points=[]
      for(let x=0;x<=w;x+=4)points.push([x,line(x)+(desert?0:rnd()*9)])
      const shade=[far,mid,near,dark][j]
      poly(shade,[...points,[w,h],[0,h]])
      if(snow&&j===0){
        const x=i===6?600:403, y=i===7?126:80
        const light=i===6?'#b8d3e5':'#fff6e6'
        poly(mid,[[x-441,463],[x-158,y+133],[x-99,y+121],[x,y],[x+142,y+173],[x+215,y+190],[x+422,463]])
        poly(near,[[x,y],[x+142,y+173],[x+215,y+190],[x+422,463],[x+33,426],[x+67,338],[x-27,209]])
        poly(light,[[x-158,y+133],[x-99,y+121],[x,y],[x+142,y+173],[x+55,y+125],[x+13,y+72],[x-5,y+155],[x-34,y+94],[x-99,y+164],[x-77,y+114]])
      }
      if(!desert&&!ocean&&j>=2){
        for(let x=0;x<w;x+=5+rnd()*15)pine(shade,x,line(x)+19,14+rnd()*(j===3?68:32))
      }
      if(desert&&j===2)for(let k=0;k<40;k++)disk('#5d364325',rnd()*w,510+rnd()*140,1+rnd()*2)
    }
    if(water){
      fill(gradient(ocean?'#ffa782':far,near,461,h),0,461,w,h-461)
      for(let j=0;j<630;j++){
        const y=462+rnd()*260
        fill(rnd()>.5?'#ffffff32':'#122d5224',rnd()*w,y,rnd()*83,1+rnd()*2)
      }
      for(let j=0;j<80;j++)fill('#fff2be97',sx+rnd()*115-82,461+rnd()*209,rnd()*64+12,1+rnd()*4)
      if(i===1){
        poly(dark,[[414,565],[600,417],[873,389],[960,340],[960,720],[564,720]])
        poly('#f8ebd1',[[663,444],[687,211],[732,211],[756,430]])
        fill('#bd4f42',681,251,57,31);fill('#bd4f42',673,321,72,31)
        fill(dark,676,203,67,12);fill(dark,685,162,49,41);fill(sun,694,169,28,29)
        poly('#b94c3f',[[668,165],[710,133],[750,165]])
        fill(dark,704,385,15,42)
      }else if(i!==6){
        const x=i===5?319:654
        poly('#fff1d6',[[x,537],[x,398],[x-73,537]])
        poly('#fad39a',[[x+6,537],[x+6,441],[x+52,537]])
        poly(dark,[[x-83,544],[x+60,544],[x+43,562],[x-53,562]])
      }
    }
    if(!desert&&!ocean){
      const edge=i%2===0?0:w
      for(let j=0;j<14;j++){
        const d=rnd()*190
        pine(dark,Math.abs(edge-d),746,130+rnd()*335-d*.58)
      }
    }
    if(i===8||i===2){
      balloon(603,182,80,'#b54e35');balloon(325,267,31,'#366477');balloon(804,250,36,'#c4804c')
    }else if(i!==6){
      for(let j=0;j<5;j++){
        const x=(sx+411)%680+65+rnd()*195,y=119+rnd()*94
        poly(dark,[[x-14,y-5],[x,y],[x+13,y-6],[x,y+5]])
      }
    }
    // A little deterministic grain keeps the demo inputs visually distinct.
    const pixels=c.getImageData(0,0,w,h)
    for(let j=0;j<pixels.data.length;j+=4){
      const noise=(rnd()-.5)*12
      for(let k=0;k<3;k++)pixels.data[j+k]+=noise
    }
    c.putImageData(pixels,0,0)
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.9))
    samples.push(new File([blob],titles[i]+'.jpg',{type:'image/jpeg',lastModified:new Date(2026,8,i<5?23:17,14,0).getTime()}))
  }
  return samples.reverse()
}
