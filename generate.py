import json, subprocess, concurrent.futures, pathlib, os, datetime, re
from urllib.parse import urlparse
from urllib.request import urlopen

ROOT = pathlib.Path(__file__).parent
OUT = ROOT / 'public'
OUT.mkdir(exist_ok=True)
LIMIT = 300
WORKERS = 16

def clean(s):
    return str(s).replace('\n', ' ').replace('\r', ' ').replace('"', "'")

def valid(u):
    return isinstance(u, str) and urlparse(u).scheme in ('http', 'https') and not any(x in u for x in '\r\n')

def check(url):
    if not valid(url): return False
    try:
        p = subprocess.run(['ffmpeg','-nostdin','-v','error','-rw_timeout','8000000','-i',url,'-map','0:v:0','-frames:v','2','-f','null','-'],capture_output=True,timeout=18)
        return p.returncode == 0
    except (OSError, subprocess.TimeoutExpired): return False

def parse_m3u(text):
    pending = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('#EXTINF:'):
            parts = re.split(r',(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)', line, maxsplit=1)
            if len(parts) != 2:
                pending = None
                continue
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', parts[0]))
            name = parts[1].strip()
            pending = {'id': attrs.get('tvg-id') or name.casefold(), 'name': name, 'group': attrs.get('group-title') or 'Другие', 'logo': attrs.get('tvg-logo',''), 'urls': []}
        elif line and not line.startswith('#'):
            if pending and valid(line):
                pending['urls'] = [line]
                yield pending
            pending = None

def atomic(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(data, encoding='utf-8')
    os.replace(tmp, path)

def test(c):
    for u in c['urls']:
        if check(u): return c, u
    return c, None

def main():
    config = json.loads((ROOT/'sources.json').read_text(encoding='utf-8-sig'))
    if isinstance(config, list): config = {'channels': config, 'playlists': []}
    channels = list(config.get('channels', []))
    errors = []
    for source in config.get('playlists', []):
        if source.get('authorized') is not True: continue
        try:
            if not valid(source['url']): raise ValueError('Invalid URL')
            with urlopen(source['url'], timeout=20) as r:
                raw = r.read(8_000_001)
            if len(raw)>8_000_000: raise ValueError('Playlist too large')
            channels.extend(parse_m3u(raw.decode('utf-8-sig', errors='replace')))
        except Exception as e:
            errors.append({'source': source.get('name','Unnamed'), 'error': type(e).__name__})
    merged = {}
    for c in channels:
        if re.search(r'18\+|adult|xxx|эрот|порно', c.get('group','')+' '+c['name'], re.I): continue
        key = str(c['id']).strip().casefold()
        if key not in merged: merged[key] = dict(c, urls=[])
        for u in c['urls']:
            if valid(u) and u not in merged[key]['urls']: merged[key]['urls'].append(u)
    candidates = list(merged.values())[:600]
    if not candidates: raise SystemExit('No authorized sources')
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i in range(0,len(candidates),32):
            results.extend(pool.map(test,candidates[i:i+32]))
            if sum(bool(u) for c,u in results)>=LIMIT: break
    selected = [(c,u) for c,u in results if u][:LIMIT]
    old = OUT/'playlist.m3u'
    if not selected: raise SystemExit('No working streams; refusing to publish')
    if old.exists() and len(selected)<old.read_text(encoding='utf-8').count('#EXTINF:')*0.5:
        raise SystemExit('Large drop; refusing to publish')
    lines=['#EXTM3U']
    for c,u in selected:
        lines.extend([f'#EXTINF:-1 tvg-id="{clean(c["id"])}" tvg-logo="{clean(c.get("logo",""))}" group-title="{clean(c.get("group","Другие"))}",{clean(c["name"])}',u])
    atomic(old,'\n'.join(lines)+'\n')
    atomic(OUT/'status.json',json.dumps({'checked_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'working':len(selected),'checked':len(results),'candidates':len(candidates),'source_errors':errors,'channels':[{'id':c['id'],'name':c['name'],'available':bool(u)} for c,u in results]},ensure_ascii=False,indent=2))
    print(f'Published {len(selected)} channels; checked {len(results)}')

if __name__ == '__main__': main()
