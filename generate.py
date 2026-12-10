import json, subprocess, concurrent.futures, pathlib, os, datetime
from urllib.parse import urlparse
ROOT=pathlib.Path(__file__).parent
OUT=ROOT/'public'
OUT.mkdir(exist_ok=True)

def check(url):
    if urlparse(url).scheme not in ('http','https'): return False
    try:
        p=subprocess.run(['ffmpeg','-nostdin','-v','error','-rw_timeout','8000000','-i',url,'-map','0:v:0','-frames:v','2','-f','null','-'],capture_output=True,timeout=18)
        return p.returncode==0
    except (OSError,subprocess.TimeoutExpired): return False

def clean(s): return str(s).replace('\n',' ').replace('\r',' ').replace('"',"'")
def test(c):
    for u in c['urls']:
        if check(u): return c,u
    return c,None

def atomic(path,data):
    tmp=path.with_suffix('.tmp'); tmp.write_text(data,encoding='utf-8'); os.replace(tmp,path)

channels=json.loads((ROOT/'sources.json').read_text())
if not channels: raise SystemExit('Add authorized channel sources to sources.json first')
ids=[c['id'] for c in channels]
if len(ids)!=len(set(ids)): raise SystemExit('Duplicate channel IDs')
channels=channels[:300]
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool: results=list(pool.map(test,channels))
lines=['#EXTM3U']; report=[]
for c,u in results:
    report.append({'id':c['id'],'name':c['name'],'available':bool(u)})
    if u:
        lines.extend([f'#EXTINF:-1 tvg-id="{clean(c["id"])}" tvg-logo="{clean(c.get("logo",""))}" group-title="{clean(c.get("group","Другие"))}",{clean(c["name"])}',u])
working=sum(r['available'] for r in report)
atomic(OUT/'status.json',json.dumps({'checked_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'working':working,'total':len(results),'channels':report},ensure_ascii=False,indent=2))
if working==0: raise SystemExit('No working streams; refusing to publish')
old=OUT/'playlist.m3u'
if old.exists() and working < old.read_text().count('#EXTINF:')*0.5: raise SystemExit('Large drop; refusing to publish')
atomic(old,'\n'.join(lines)+'\n')
