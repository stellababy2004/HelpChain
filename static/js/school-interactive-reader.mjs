
const $=s=>document.querySelector(s), sheets=[...document.querySelectorAll('.sheet')], strokes=new Map();
let pdf=null, first=1, tool='pen', active=null, pdfjs=null, fileName='';
const status=t=>$('#status').textContent=t;
const annotationsUrl=(/^(\/parents\/|\/teachers\/)/.test(document.body.dataset.annotationsUrl)) ? document.body.dataset.annotationsUrl : '';
const savedPayload=()=>({version:1,strokes:Object.fromEntries([...strokes].map(([page,items])=>[page,items.map(({tool,color,points,page})=>({tool,color,points,page}))]))});
async function loadAnnotations(){
 if(!annotationsUrl)return;
 const r=await fetch(annotationsUrl,{credentials:'same-origin',cache:'no-store'});
 if(!r.ok)throw Error('annotations read failed');
 const data=await r.json();if(data.version!==1||!data.strokes||typeof data.strokes!=='object')throw Error('invalid annotations');
 strokes.clear();
 for(const [page,items] of Object.entries(data.strokes)){if(Array.isArray(items))strokes.set(Number(page),items)}
 await render();
}
async function saveAnnotations(){
 if(!annotationsUrl||!pdf)return;
 const button=$('#save');button.disabled=true;
 try{
  const r=await fetch(annotationsUrl,{method:'PUT',credentials:'same-origin',cache:'no-store',
   headers:{'Content-Type':'application/json','X-CSRFToken':document.body.dataset.csrf},
   body:JSON.stringify(savedPayload())});
  if(!r.ok)throw Error('save failed');
  status('Рисунките са запазени успешно.');
 }catch(e){status('Запазването не успя. Не затваряй страницата; опитай отново.')}
 finally{button.disabled=false}
}
$('#save').onclick=saveAnnotations;
if(annotationsUrl)$('#save').hidden=false;
async function loadPdfJs(){
  if(pdfjs)return pdfjs;
  // Prototype dependency; production must self-host a pinned, reviewed build.
  pdfjs=await import('../vendor/pdfjs/pdf.min.mjs');
  pdfjs.GlobalWorkerOptions.workerSrc=new URL('../vendor/pdfjs/pdf.worker.min.mjs', import.meta.url).href;
  return pdfjs;
}
function setupCanvas(canvas,w,h){canvas.width=w;canvas.height=h}
function drawStrokes(canvas,items){const ctx=canvas.getContext('2d');ctx.clearRect(0,0,canvas.width,canvas.height);for(const s of items){if(!s.points.length)continue;ctx.beginPath();ctx.lineJoin='round';ctx.lineCap='round';ctx.lineWidth=s.tool==='marker'?18: s.tool==='eraser'?24:3;ctx.strokeStyle=s.tool==='marker'?s.color+'66':s.color;ctx.globalCompositeOperation=s.tool==='eraser'?'destination-out':'source-over';ctx.moveTo(s.points[0][0]*canvas.width,s.points[0][1]*canvas.height);for(const [x,y] of s.points.slice(1))ctx.lineTo(x*canvas.width,y*canvas.height);if(s.points.length===1){const [x,y]=s.points[0];ctx.lineTo(x*canvas.width+.1,y*canvas.height+.1)}ctx.stroke()}ctx.globalCompositeOperation='source-over'}
async function render(){if(!pdf)return;const token=++render.token;for(let i=0;i<2;i++){const n=first+i,box=sheets[i],paper=box.querySelector('.paper'),ink=box.querySelector('.ink');box.classList.toggle('hidden',n>pdf.numPages);if(n>pdf.numPages)continue;const page=await pdf.getPage(n);if(token!==render.token)return;const view=page.getViewport({scale:1.3});setupCanvas(paper,Math.ceil(view.width),Math.ceil(view.height));setupCanvas(ink,paper.width,paper.height);await page.render({canvasContext:paper.getContext('2d'),viewport:view}).promise;if(token!==render.token)return;drawStrokes(ink,strokes.get(n)||[])}$('#counter').textContent=`Страници ${first}–${Math.min(first+1,pdf.numPages)} от ${pdf.numPages}`;$('#prev').disabled=first===1;$('#next').disabled=first+2>pdf.numPages}
render.token=0;
async function loadFile(file){if(!file)return;if(file.type!=='application/pdf'&&!file.name.toLowerCase().endsWith('.pdf')){status('Избери PDF файл.');return}try{status('Зареждане…');const lib=await loadPdfJs();pdf=await lib.getDocument({data:new Uint8Array(await file.arrayBuffer())}).promise;fileName=file.name;first=1;strokes.clear();await render();status('Готово — рисувай с пръст, стилус или мишка.')}catch(err){pdf=null;status('PDF не се зареди. Проверете връзката или формата на файла.')}}
$('#pdf').addEventListener('change',e=>loadFile(e.target.files[0]));
if((/^(\/parents\/|\/teachers\/)/.test(document.body.dataset.pdfUrl))){$('#pdf').hidden=true;fetch(document.body.dataset.pdfUrl,{credentials:'same-origin',cache:'no-store'}).then(async response=>{if(!response.ok)throw Error('unauthorized');return new File([await response.blob()],'Урок.pdf',{type:'application/pdf'})}).then(async file=>{await loadFile(file);if(pdf)await loadAnnotations()}).catch(()=>status('Нямате достъп до PDF урока или файлът не е наличен.'));}
document.querySelectorAll('[data-tool]').forEach(b=>b.addEventListener('click',()=>{tool=b.dataset.tool;document.querySelectorAll('[data-tool]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)))}));
function point(e,canvas){const r=canvas.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))]}
sheets.forEach((box,i)=>{const canvas=box.querySelector('.ink');canvas.addEventListener('pointerdown',e=>{if(!pdf||first+i>pdf.numPages)return;canvas.setPointerCapture(e.pointerId);active={pointer:e.pointerId,page:first+i,tool,color:$('#color').value,points:[point(e,canvas)]};const arr=strokes.get(active.page)||[];arr.push(active);strokes.set(active.page,arr);drawStrokes(canvas,arr)});canvas.addEventListener('pointermove',e=>{if(!active||active.pointer!==e.pointerId||active.page!==first+i)return;active.points.push(point(e,canvas));drawStrokes(canvas,strokes.get(active.page))});const end=e=>{if(active&&active.pointer===e.pointerId)active=null};canvas.addEventListener('pointerup',end);canvas.addEventListener('pointercancel',end)});
$('#prev').onclick=()=>{if(first>1){first-=2;render()}};$('#next').onclick=()=>{if(pdf&&first+2<=pdf.numPages){first+=2;render()}};
$('#clear').onclick=()=>{if(!pdf)return;strokes.delete(first);strokes.delete(first+1);render()};
$('#export').onclick=()=>{if(!pdf)return;const data={version:1,sourceFileName:fileName,pageCount:pdf.numPages,strokes:Object.fromEntries(strokes)};const blob=new Blob([JSON.stringify(data)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='helpchain-lesson-annotations.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
