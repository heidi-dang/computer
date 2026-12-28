"""Exercise actual production Mermaid modules in sandboxed Chromium."""
import functools,http.server,json,pathlib,subprocess,tempfile,threading
root=pathlib.Path(__file__).resolve().parents[1]
m=json.loads((root/'.svelte-kit/output/client/.vite/manifest.json').read_text())
def module(suffix):
    matches=[v['file'] for k,v in m.items() if k.endswith(suffix)]
    assert len(matches)==1,matches
    return '/'+matches[0]
mermaid=module('mermaid/dist/mermaid.core.mjs'); elk=module('layout-elk/dist/mermaid-layout-elk.core.mjs')
html=f'''<html><body><div id="out">PENDING</div><script type="module">
import mermaid from {json.dumps(mermaid)};
import layouts from {json.dumps(elk)};
try {{ mermaid.registerLayoutLoaders(layouts); mermaid.initialize({{startOnLoad:false,securityLevel:'strict'}});
for(const [id,code] of [['ordinary','graph TD; A-->B'],['elk','---\\nconfig:\\n  layout: elk\\n---\\ngraph TD; A-->B']]) {{ const r=await mermaid.render(id,code); if(!r.svg.includes('<svg'))throw Error(id); }}
document.getElementById('out').textContent='PASS'; }} catch(e) {{document.getElementById('out').textContent='FAIL '+e.stack;}}
</script></body></html>'''.encode()
requests=[]
class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        requests.append(self.path)
        if self.path=='/cptr-smoke':
            self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(html)
        else: super().do_GET()
server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(root/'build')))
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    profile=tempfile.mkdtemp(prefix='cptr-chromium-')
    js = """const {chromium}=require('/home/shacker/Workspace/cptr-browser-lab/node_modules/playwright'); (async()=>{const b=await chromium.launch({executablePath:'/snap/bin/chromium',chromiumSandbox:true,headless:true});try{const p=await b.newPage();p.on('console',m=>console.log('console',m.type(),m.text()));p.on('pageerror',e=>console.log('pageerror',e.stack));p.on('requestfailed',r=>console.log('requestfailed',r.url(),r.failure()));await p.goto(process.argv[1]);await p.waitForFunction(()=>document.querySelector('#out').textContent!=='PENDING',{},{timeout:60000});const result=await p.locator('#out').textContent();console.log(result);if(result!=='PASS')process.exitCode=1;}finally{await b.close()}})().catch(e=>{console.error(e);process.exitCode=1})"""
    r=subprocess.run(['node','-e',js,f'http://127.0.0.1:{server.server_port}/cptr-smoke'],capture_output=True,text=True,timeout=100)
    print(r.stdout);print(r.stderr);assert r.returncode==0;assert any('elk-worker-fragment-' in x for x in requests)
finally: server.shutdown();server.server_close()
