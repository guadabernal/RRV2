"""Read-only loopback viewer: bounded independent bodies and automatic recovery."""
PAGE = r'''<!doctype html><meta charset="utf-8"><title>Robot camera</title>
<style>body{font:16px system-ui;max-width:800px;margin:2em auto;padding:1em;background:#202124;color:#eee}img{display:block;max-width:100%;min-height:120px;margin-top:1em}button,select{font:inherit;margin-right:.5em}small{display:block;margin-top:1em}</style>
<h1>Robot camera</h1><select id="robot" aria-label="Robot"></select><button id="play">Play</button><button id="pause">Pause</button>
<p id="status" role="status">Waiting for a camera</p><img id="view" alt="Latest complete camera frame">
<small>Read-only host viewer. The last good image stays visible during recovery. Registry association does not authenticate camera HTTP images.</small>
<script>
const robots=document.getElementById('robot'),view=document.getElementById('view'),status=document.getElementById('status');
let running=false,epoch=0,timer=null,active=null,failures=0,last='',shown=null,instance=null;
function message(text){status.textContent=text;}
function pause(){running=false;epoch++;clearTimeout(timer);timer=null;if(active)active.abort();message('Paused — last good image');}
function play(){pause();running=true;failures=0;last='';message('Connecting');schedule(0);}
function schedule(ms){if(running){clearTimeout(timer);timer=setTimeout(tick,ms);}}
function number(value){if(!/^[0-9]{1,20}$/.test(value||''))throw Error('metadata');let n=BigInt(value);if(n<1n||n>18446744073709551615n)throw Error('metadata');return n;}
async function body(response,cap){
 const length=Number(response.headers.get('Content-Length'));if(!Number.isInteger(length)||length<1||length>cap||!response.body)throw Error('size');
 const reader=response.body.getReader(),bytes=new Uint8Array(length);let total=0;
 try{while(true){const chunk=await reader.read();if(chunk.done)break;if(total+chunk.value.length>length)throw Error('size');bytes.set(chunk.value,total);total+=chunk.value.length;}if(total!==length)throw Error('incomplete');return new Blob([bytes],{type:response.headers.get('Content-Type')});}
 finally{reader.releaseLock();}
}
async function tick(){
 if(!running||active)return;
 const current=epoch,controller=new AbortController();active=controller;
 const timeout=setTimeout(()=>controller.abort(),6000);let candidate=null,probe=null,delay=1000;
 const aborted=new Promise((_,reject)=>controller.signal.addEventListener('abort',()=>reject(Error('timeout')),{once:true}));aborted.catch(()=>{});
 try{
  const roster=await fetch('/robots',{signal:controller.signal,cache:'no-store'});if(!roster.ok)throw Error('roster');
  const currentInstance=roster.headers.get('X-Host-Viewer-Instance');if(!/^[0-9a-f]{32}$/.test(currentInstance||''))throw Error('host instance');if(currentInstance!==instance){instance=currentInstance;last='';}
  const list=JSON.parse(await (await body(roster,8192)).text());if(!Array.isArray(list)||list.length>16)throw Error('roster');
  const selected=robots.value;robots.replaceChildren();
  for(const item of list){if(!/^[0-9a-f]{12,16}$/.test(item.key))throw Error('robot');const option=document.createElement('option');option.value=item.key;option.textContent=item.key+(item.connected?'':' (offline)');robots.append(option);}
  if(list.some(x=>x.key===selected))robots.value=selected;
  if(robots.value!==selected)last='';
  if(!robots.value)throw Error('offline');
  const response=await fetch('/frame/'+robots.value+'?after='+encodeURIComponent(last),{signal:controller.signal,cache:'no-store'});
  if(!response.ok||response.headers.get('Content-Type')!=='image/jpeg'||response.headers.get('X-Host-Viewer-Instance')!==instance)throw Error('camera');
  const generation=number(response.headers.get('X-Host-Camera-Generation')),id=number(response.headers.get('X-Camera-Frame-Id'));
  const previous=last.split(':');if(last&&(generation<BigInt(previous[0])||(generation===BigInt(previous[0])&&id<=BigInt(previous[1]))))throw Error('stale');
  const blob=await body(response,262144);candidate=URL.createObjectURL(blob);probe=new Image();probe.src=candidate;
  await Promise.race([probe.decode(),aborted]);if(!running||epoch!==current||controller.signal.aborted)return;
  view.src=candidate;if(shown)URL.revokeObjectURL(shown);shown=candidate;candidate=null;last=generation+':'+id;failures=0;message('Live — latest complete image');
 }catch(error){if(running&&epoch===current){failures=Math.min(5,failures+1);delay=[1000,2000,4000,8000,30000][failures-1];message('Reconnecting — last good image');}}
 finally{clearTimeout(timeout);if(probe)probe.src='';if(candidate)URL.revokeObjectURL(candidate);active=null;if(running)schedule(epoch===current?delay:0);}
}
document.getElementById('play').onclick=play;document.getElementById('pause').onclick=pause;robots.onchange=()=>{last='';play();};
window.addEventListener('pagehide',pause);play();
</script>'''
