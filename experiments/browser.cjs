// Launch only a disposable offline browser profile for our neutral file:// example.
const {spawn}=require('node:child_process'), fs=require('node:fs'), path=require('node:path');
const {pathToFileURL}=require('node:url');
const out=path.resolve(process.argv[2]);
const target=JSON.parse(fs.readFileSync(path.join(out,'summary.json'))).report;
const profile=fs.mkdtempSync(path.join(out,'browser-'));
const chrome=spawn(process.argv[3],['--headless=new','--disable-sync','--disable-background-networking',
 '--disable-extensions','--disable-default-apps','--disable-component-update','--no-default-browser-check',
 '--no-first-run','--disable-gpu','--metrics-recording-only','--disable-quic','--no-proxy-server',
 '--host-resolver-rules=MAP * ~NOTFOUND','--remote-debugging-port=0','--remote-debugging-address=127.0.0.1',
 '--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
const wait=ms=>new Promise(r=>setTimeout(r,ms));
let socket, seq=0, callbacks=new Map(), issue=[], network=[];
const send=(method,params={})=>new Promise((resolve,reject)=>{
 callbacks.set(++seq,{resolve,reject});socket.send(JSON.stringify({id:seq,method,params}));
});
async function evaluate(expression){
 const reply=await send('Runtime.evaluate',{expression,returnByValue:true});
 if(reply.exceptionDetails)throw Error(JSON.stringify(reply.exceptionDetails));
 return reply.result.value;
}
async function shot(name){
 const result=await send('Page.captureScreenshot',{format:'png'});
 fs.writeFileSync(path.join(out,name+'.png'),Buffer.from(result.data,'base64'));
}
async function main(){
 const active=path.join(profile,'DevToolsActivePort');
 for(let i=0;i<100&&!fs.existsSync(active);i++)await wait(100);
 const port=fs.readFileSync(active,'utf8').split('\n')[0].trim();
 const pages=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
 socket=new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
 await new Promise(resolve=>socket.onopen=resolve);
 socket.onmessage=({data})=>{
  const msg=JSON.parse(data);
  if(msg.id&&callbacks.has(msg.id)){
    let cb=callbacks.get(msg.id);callbacks.delete(msg.id);
    if(msg.error)cb.reject(Error(JSON.stringify(msg.error)));else cb.resolve(msg.result);
  }
  if(msg.method==='Runtime.exceptionThrown')issue.push(msg.params);
  if(msg.method==='Network.requestWillBeSent'&&/^https?:/.test(msg.params.request.url))network.push('external');
 };
 for(const name of ['Network','Runtime','Page'])await send(name+'.enable');
 await send('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
 await send('Emulation.setDeviceMetricsOverride',{width:1280,height:940,deviceScaleFactor:1,mobile:false});
 await send('Page.navigate',{url:pathToFileURL(path.join(target,'index.html')).href});
 await wait(550);
 await shot('overview');
 const checks=await evaluate('('+function(){
   const select=id=>document.getElementById(id);
   const change=(id,value)=>{let el=select(id);el.value=value;el.dispatchEvent(new Event('input'))};
   const visible=()=>[...document.querySelectorAll('.case:not([hidden])')];
   let all=visible().length;
   change('status','SURVIVED');
   const survivors=visible().length;
   change('file','gate.py');change('fn','adult');change('search','boundary');
   const filtered=visible().length;
   visible()[0].open=true;
   const tip=visible()[0].querySelector('.tip').textContent;
   const spans=[...visible()[0].querySelectorAll('pre span')];
   const diff=visible()[0].querySelector('pre').textContent.includes('>= 18') &&
      spans.length>=4 && spans.every((s,i)=>!i || s.offsetTop>spans[i-1].offsetTop);
   return {all,survivors,filtered,tip,diff,noImg:!document.querySelector('img'),
      links:[...document.links].map(x=>x.getAttribute('href'))};
 }.toString()+')()');
 await shot('detail');
 const sorted=await evaluate("document.getElementById('search').value='';document.getElementById('sort').value='time';document.getElementById('sort').dispatchEvent(new Event('input'));[...document.querySelectorAll('.case')].map(x=>+x.dataset.time).every((v,i,a)=>i===0||a[i-1]>=v)");
 console.log(JSON.stringify({checks,sorted,issue,network}));
 if(checks.all!==4||checks.survivors!==3||checks.filtered!==1||!checks.diff||!checks.tip.includes('18')||
    !checks.noImg||!sorted||issue.length||network.length||checks.links.length!==2||
    !checks.links.every(x=>fs.existsSync(path.join(target,x))))throw Error('offline checks failed');
}
const timer=setTimeout(()=>{chrome.kill();process.exit(2)},30000);
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{
 if(socket&&socket.readyState===1){socket.send(JSON.stringify({id:++seq,method:'Browser.close'}));socket.close();}
 await wait(1200);if(chrome.exitCode===null)chrome.kill();
 clearTimeout(timer);
});
