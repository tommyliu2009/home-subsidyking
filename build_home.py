#!/usr/bin/env python3
"""build_home.py —— home.subsidyking.tw 總首頁產生器（仁禾管理顧問）
1. 讀 sites.json（人工維護清單）＋ GitHub Pages 自訂網域，找出新出現／消失的網站
2. 逐站檢查：HTTPS 狀態碼、憑證、頁面顯示的更新日期、GA、仁禾廣告、指定資源、回應時間（每站間隔，逾時 20 秒）
3. 產生 site/index.html、status.json、robots.txt、sitemap.xml、llms.txt
輸出 NOTIFY 行：新網站、消失網站、新亮紅燈的網站。結束碼 0＝成功。
用法：python3 build_home.py [--no-discover]
"""
import json, os, re, sys, ssl, time, html, socket, subprocess, datetime as dt, urllib.request, urllib.error
from urllib.parse import urlparse, urljoin

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = HERE   # 產生的網頁直接放在 repo 根目錄（GitHub Pages 來源：main 分支根目錄）
TZ = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime.now(TZ)
TODAY = NOW.date()
UA = 'Mozilla/5.0 (compatible; RenheHomePortal/1.0; +https://home.subsidyking.tw/)'
HOST = 'home.subsidyking.tw'
BASE = 'https://' + HOST + '/'
CATS = ['補助', '標案', '新聞', '金流/股票', '教育/場地', '仁禾', '其他']
SEC_LABEL = {'grok': 'Grok Bot 維護', 'lianzhi': '聯智網站', 'muse': 'Muse 維護', 'monitor': '只監看', 'other': '其他已建網站'}
WHO_LABEL = {'grok': 'Grok Bot 維護', 'muse': 'Muse 維護', 'monitor': '只監看'}
SECTIONS = ['grok', 'lianzhi', 'muse', 'monitor', 'other']

cfg = json.load(open(os.path.join(HERE, 'sites.json'), encoding='utf8'))
sites = cfg['sites']
STALE = int(cfg.get('stale_days', 2))
prev_path = os.path.join(HERE, 'state.json')
prev = json.load(open(prev_path, encoding='utf8')) if os.path.exists(prev_path) else {}
notify = []

# ---------- 探索 GitHub Pages 自訂網域 ----------
def discover():
    found = {}
    try:
        out = subprocess.run(['gh', 'repo', 'list', 'tommyliu2009', '--limit', '200', '--json', 'name,isArchived'],
                             capture_output=True, text=True, timeout=120)
        repos = [r['name'] for r in json.loads(out.stdout) if not r.get('isArchived')]
    except Exception as e:
        print('WARN 讀不到 repo 清單：', e); return None
    for r in repos:
        p = subprocess.run(['gh', 'api', f'repos/tommyliu2009/{r}/pages'], capture_output=True, text=True, timeout=60)
        if p.returncode != 0: continue
        try: info = json.loads(p.stdout)
        except Exception: continue
        cname = info.get('cname')
        url = ('https://' + cname + '/') if cname else info.get('html_url')
        found[r] = url
    return found

known_repos = {s.get('repo') for s in sites if s.get('repo')}
known_urls = {s['url'].rstrip('/').lower() for s in sites}
excluded = set(cfg.get('exclude_repos', []))
disc = None if '--no-discover' in sys.argv else discover()
new_found = []
if disc is not None:
    for r, url in sorted(disc.items()):
        if r in known_repos or r in excluded: continue
        if url and url.rstrip('/').lower() in known_urls: continue
        host = urlparse(url).hostname if url else ''
        if host in cfg.get('exclude_hosts', []): continue
        new_found.append((r, url))
    gone = sorted(r for r in known_repos if r not in disc)
    prev_new = set(prev.get('discovered_unlisted', []))
    for r, url in new_found:
        if r not in prev_new:
            notify.append(f'NOTIFY 新網站（GitHub Pages 有、清單沒有）：{r} {url}，請確認是否加入 sites.json')
    for r in gone:
        notify.append(f'NOTIFY 清單中的 repo 已不存在或已封存：{r}')

# ---------- 檢查 ----------
def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'zh-TW'})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(3_000_000).decode('utf8', 'replace')
            return r.status, body, time.time() - t0, None, r.geturl()
    except urllib.error.HTTPError as e:
        return e.code, '', time.time() - t0, None, url
    except urllib.error.URLError as e:
        reason = e.reason
        cert = isinstance(reason, ssl.SSLError) or 'CERTIFICATE' in str(reason).upper()
        return 0, '', time.time() - t0, ('cert' if cert else 'conn', str(reason)[:120]), url
    except Exception as e:
        return 0, '', time.time() - t0, ('conn', str(e)[:120]), url

def cert_info(host):
    """回傳 (ok, 說明, 到期日)"""
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=15) as s:
            with ctx.wrap_socket(s, server_hostname=host) as ss:
                c = ss.getpeercert()
        exp = dt.datetime.strptime(c['notAfter'], '%b %d %H:%M:%S %Y %Z').replace(tzinfo=dt.timezone.utc)
        return True, 'OK', exp.astimezone(TZ).date()
    except ssl.SSLCertVerificationError as e:
        return False, (e.verify_message or str(e))[:80], None
    except Exception as e:
        return False, str(e)[:80], None

DATE_RE = r'(20\d\d)\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})'
LABELS = ['資料更新', '最後更新', '更新時間', '更新日期', '產生日', '最後核對日', '核對日', '內容更新']
def page_date(body):
    t = re.sub(r'<script.*?</script>|<style.*?</style>', '', body, flags=re.S | re.I)
    t = html.unescape(re.sub(r'<[^>]+>', ' ', t))
    t = re.sub(r'\s+', ' ', t)
    for lab in LABELS:
        for m in re.finditer(re.escape(lab), t):
            seg = t[m.end():m.end() + 30]
            d = re.search(DATE_RE, seg)
            if d:
                try:
                    day = dt.date(int(d.group(1)), int(d.group(2)), int(d.group(3)))
                except ValueError:
                    continue
                tm = re.search(r'(\d\d:\d\d)', seg[d.end():d.end() + 8])
                return day, (day.isoformat() + (' ' + tm.group(1) if tm else '')), lab
    return None, None, None

def check(s):
    url = s['url']; host = urlparse(url).hostname
    res = {'checked': NOW.strftime('%Y-%m-%d %H:%M')}
    code, body, secs, err, final = fetch(url)
    if code == 0 and err and err[0] == 'conn':
        time.sleep(3); code, body, secs, err, final = fetch(url)   # 連線失敗重試一次
    res['http'] = code; res['secs'] = round(secs, 2)
    https_ok = True; cert_note = ''
    if url.startswith('https://'):
        ok, msg, exp = cert_info(host)
        https_ok = ok
        if not ok:
            cert_note = msg
        elif exp and (exp - TODAY).days < 14:
            cert_note = f'憑證 {(exp - TODAY).days} 天後到期'
        res['cert_expires'] = exp.isoformat() if exp else None
    res['https_ok'] = https_ok
    red, yellow = [], []
    served_insecure = False
    if code == 0 and err and err[0] == 'cert':
        # 憑證有問題：用不驗證的方式確認網站本身是否有回應
        try:
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=20, context=ctx) as r:
                code = r.status; body = r.read(3_000_000).decode('utf8', 'replace'); served_insecure = True
                res['http'] = code
        except Exception:
            pass
    if code == 0:
        red.append('無法連線' + ('（憑證錯誤）' if err and err[0] == 'cert' else ''))
    elif code >= 500:
        red.append(f'HTTP {code} 伺服器錯誤')
    elif code >= 400:
        red.append(f'HTTP {code}')
    elif code != 200:
        yellow.append(f'HTTP {code}')
    if not https_ok:
        note = '憑證未核發或不相符' if re.search(r'not match|Hostname|unable to get|self.signed|expired', cert_note, re.I) else 'HTTPS 憑證錯誤'
        if 'expired' in cert_note.lower(): note = '憑證已過期'
        if code == 200 or served_insecure:
            red.append(note + '，瀏覽器會顯示不安全警告')
        elif not red:
            red.append(note)
    elif cert_note:
        yellow.append(cert_note)
    day, dstr, lab = page_date(body) if body else (None, None, None)
    res['updated'] = dstr; res['updated_label'] = lab
    if day and day <= TODAY and s.get('daily'):
        age = (TODAY - day).days
        if age > STALE:
            yellow.append(f'資料停在 {day.isoformat()}（{age} 天未更新）')
    if body and s.get('expect_ga') and s['expect_ga'] not in body:
        yellow.append(f'缺少 GA {s["expect_ga"]}')
    if body and s.get('check_ad') and not ('tommyliu2009@gmail.com' in body and 'Line 帳號: tommyliu2009' in body):
        yellow.append('仁禾三行廣告不完整')
    for a in s.get('assets', []):
        ac, _, _, _, _ = fetch(urljoin(url, a), 20)
        if ac != 200:
            yellow.append(f'{a.lstrip("/").split("/")[-1]} {ac if ac else "無法連線"}')
        time.sleep(0.5)
    if secs > 8 and code == 200:
        yellow.append(f'回應慢（{secs:.1f} 秒）')
    if s.get('placeholder'):
        yellow.append('保留中，尚無正式內容')
    res['light'] = 'red' if red else ('yellow' if yellow else 'green')
    res['notes'] = red + yellow
    return res

results = {}
for s in sites:
    try:
        results[s['url']] = check(s)
    except Exception as e:
        results[s['url']] = {'http': 0, 'https_ok': False, 'updated': None, 'light': 'red', 'notes': ['檢查程式錯誤：' + str(e)[:60]], 'checked': NOW.strftime('%Y-%m-%d %H:%M')}
    time.sleep(0.8)

prev_lights = prev.get('lights', {})
for s in sites:
    u = s['url']; L = results[u]['light']
    if L == 'red' and prev_lights.get(u) != 'red':
        notify.append(f'NOTIFY 網站異常（紅燈）：{s["name"]} {u}：' + '；'.join(results[u]['notes']))
prev_urls = set(prev.get('listed', []))
cur_urls = {s['url'] for s in sites}
if prev_urls:
    for u in sorted(cur_urls - prev_urls): notify.append(f'NOTIFY 清單新增網站：{u}')
    for u in sorted(prev_urls - cur_urls): notify.append(f'NOTIFY 清單移除網站：{u}')

# ---------- 產生頁面 ----------
def esc(x): return html.escape(str(x if x is not None else ''), quote=True)
LIGHT_TXT = {'green': '正常', 'yellow': '注意', 'red': '異常'}

def card(s):
    r = results[s['url']]
    L = r['light']
    host = urlparse(s['url']).hostname
    path = urlparse(s['url']).path.rstrip('/')
    show_host = host + (path if 'github.io' in host or 'sites.google.com' in host else '')
    upd = r.get('updated') or '頁面未顯示'
    https = 'HTTPS 正常' if r.get('https_ok') else 'HTTPS 憑證問題'
    notes = ''
    if L != 'green' and r['notes']:
        notes = f'<p class="note n-{L}">⚠ ' + esc('；'.join(r['notes'])) + '</p>'
    search = ' '.join([s['name'], s['intro'], s['category'], WHO_LABEL.get(s.get('maintainer', s['section']), ''), show_host]).lower()
    return f'''<article class="card l-{L}" data-s="{esc(search)}" data-light="{L}" data-href="{esc(s['url'])}">
<div class="ch"><span class="dot" title="{LIGHT_TXT[L]}" aria-label="狀態：{LIGHT_TXT[L]}"></span><h3><a href="{esc(s['url'])}" target="_blank" rel="noopener">{esc(s['name'])}</a></h3><span class="badge b-{L}">{LIGHT_TXT[L]}</span></div>
<p class="intro">{esc(s['intro'])}</p>
<p class="meta"><span><a class="dom" href="{esc(s['url'])}" target="_blank" rel="noopener">{esc(show_host)}</a></span><span>HTTP {esc(r.get('http') or '—')}</span><span>{esc(https)}</span></p>
<p class="meta"><span>資料更新：{esc(upd)}</span><span class="who">{esc(WHO_LABEL.get(s.get('maintainer', s['section']), ''))}</span></p>
{notes}
</article>'''

def section_html(sec, title, desc):
    ss = [s for s in sites if s['section'] == sec]
    if not ss: return ''
    groups = []
    if sec == 'grok':
        for c in CATS:
            g = [s for s in ss if s['category'] == c]
            if g: groups.append((c, g))
    else:
        groups.append((None, ss))
    out = [f'<section class="sec" id="{sec}"><h2>{esc(title)} <small>{len(ss)} 站</small></h2><p class="sd">{esc(desc)}</p>']
    for c, g in groups:
        if c: out.append(f'<h3 class="cat">{esc(c)} <small>{len(g)} 站</small></h3>')
        out.append('<div class="grid">' + '\n'.join(card(s) for s in g) + '</div>')
    out.append('</section>')
    return '\n'.join(out)

counts = {k: sum(1 for s in sites if results[s['url']]['light'] == k) for k in ('green', 'yellow', 'red')}
stamp = NOW.strftime('%Y-%m-%d %H:%M')

CSS = '''
:root{--bg:#fbf5ec;--card:#fffaf3;--ink:#3b2618;--muted:#7a5a42;--amber:#d98a1f;--terra:#b5532a;--deep:#7a3418;--line:#ecd9c2;--red:#c0392b;--yellow:#e0a100;--green:#3a9a3a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:"Noto Sans TC","PingFang TC","Microsoft JhengHei",system-ui,sans-serif;line-height:1.6}
a{color:var(--deep)}
header.top{background:linear-gradient(135deg,#c8642a,#e2a13a);color:#fff;padding:28px 16px 24px}
.wrap{max-width:1180px;margin:0 auto;padding:0 16px}
header.top h1{margin:0 0 6px;font-size:1.9rem}header.top p{margin:0;opacity:.95}
.stats{display:flex;flex-wrap:wrap;gap:10px;margin-top:14px}
.stat{background:rgba(255,255,255,.18);border-radius:10px;padding:6px 12px;font-size:.95rem}
.dot{display:inline-block;width:14px;height:14px;border-radius:50%;flex:none;box-shadow:0 0 0 2px rgba(0,0,0,.06)}
.stat .dot{margin-right:6px;vertical-align:-2px}
.l-green .dot,.dot.green{background:var(--green)}.l-yellow .dot,.dot.yellow{background:var(--yellow)}.l-red .dot,.dot.red{background:var(--red)}
.tools{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:18px auto 4px}
.tools input{flex:1 1 240px;padding:10px 14px;border:2px solid var(--line);border-radius:10px;font-size:1rem;background:#fff}
.tools button{border:2px solid var(--line);background:#fff;border-radius:999px;padding:7px 14px;cursor:pointer;color:var(--ink);font-size:.95rem}
.tools button.on{background:var(--terra);border-color:var(--terra);color:#fff}
nav.jump{margin:8px auto 0;display:flex;flex-wrap:wrap;gap:8px}nav.jump a{background:#fff;border:1px solid var(--line);border-radius:999px;padding:4px 12px;text-decoration:none;font-size:.92rem}
.sec{margin:26px auto 0}.sec h2{color:var(--deep);border-left:6px solid var(--amber);padding-left:10px;margin:0 0 4px}.sec h2 small,.cat small{color:var(--muted);font-weight:normal;font-size:.85rem}
.sd{margin:0 0 10px;color:var(--muted);font-size:.95rem}
.cat{margin:16px 0 8px;color:var(--terra);font-size:1.1rem}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:14px}
.card{position:relative;cursor:pointer;background:var(--card);border:1px solid var(--line);border-top:5px solid var(--amber);border-radius:12px;padding:14px;box-shadow:0 1px 3px rgba(90,50,20,.06)}
.card.l-red{border-top-color:var(--red)}.card.l-yellow{border-top-color:var(--yellow)}
.ch{display:flex;align-items:center;gap:8px}.ch h3{margin:0;font-size:1.08rem;flex:1}.ch h3 a{text-decoration:none}.ch h3 a::after{content:'';position:absolute;inset:0;border-radius:12px}.card:hover{box-shadow:0 3px 10px rgba(90,50,20,.16)}.dom{position:relative;z-index:1}.card a:focus-visible{outline:2px solid var(--terra)}
.badge{font-size:.78rem;border-radius:999px;padding:1px 9px;color:#fff}.b-green{background:var(--green)}.b-yellow{background:#b88200}.b-red{background:var(--red)}
.intro{margin:8px 0;font-size:.95rem}
.meta{margin:2px 0;display:flex;flex-wrap:wrap;gap:4px 12px;font-size:.82rem;color:var(--muted)}
.who{background:#f4e3cc;border-radius:6px;padding:0 6px}
.note{margin:8px 0 0;font-size:.86rem;border-radius:8px;padding:6px 9px}
.n-yellow{background:#fdf1cf;color:#6d4c00}.n-red{background:#fbe0dc;color:#8a2419}
footer{margin-top:36px;background:#f3e4d0;border-top:3px solid var(--amber);padding:20px 0;color:var(--ink);font-size:.92rem}
footer .ad{margin-top:8px;line-height:1.7}
.legend{font-size:.88rem;color:var(--muted);margin:10px auto 0}
@media (max-width:480px){header.top h1{font-size:1.5rem}.grid{grid-template-columns:1fr}.wrap{padding:0 12px}}
'''

JS = '''
(function(){var q=document.getElementById('q'),bs=[].slice.call(document.querySelectorAll('.tools button')),f='all';
function run(){var v=(q.value||'').trim().toLowerCase();
document.querySelectorAll('.card').forEach(function(c){var ok=(f==='all'||c.dataset.light===f)&&(!v||c.dataset.s.indexOf(v)>=0);c.style.display=ok?'':'none';});
document.querySelectorAll('.sec').forEach(function(s){var any=[].slice.call(s.querySelectorAll('.card')).some(function(c){return c.style.display!=='none'});s.style.display=any?'':'none';
s.querySelectorAll('.cat').forEach(function(h){var g=h.nextElementSibling;var a=g&&[].slice.call(g.querySelectorAll('.card')).some(function(c){return c.style.display!=='none'});h.style.display=a?'':'none';if(g)g.style.display=a?'':'none';});});}
q.addEventListener('input',run);bs.forEach(function(b){b.addEventListener('click',function(){f=b.dataset.f;bs.forEach(function(x){x.classList.toggle('on',x===b)});run();});});})();
'''

body = '\n'.join([
    section_html('grok', 'Grok Bot 維護的網站', '每天自動更新與檢查的網站，依類別排列。'),
    section_html('lianzhi', '聯智網站', '聯智有限公司與第二大腦學院相關網站。'),
    section_html('muse', 'Muse 維護的網站', '由 Muse 維護，這裡只列連結與狀態。'),
    section_html('monitor', '只監看的網站', '只做狀態監看，不修改內容。'),
    section_html('other', '其他已建網站', ''),
])

page = f'''<!doctype html>
<html lang="zh-Hant-TW">
<head>
<meta charset="utf-8">
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-7374EDFKBH"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','G-7374EDFKBH');</script>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>網站總覽｜補助、標案、新聞與合作網站一站導覽</title>
<meta name="description" content="建立與維護的網站總覽：補助、標案、新聞、政府金流、課程與場地等網站，附各站簡介與每日狀態燈號。">
<link rel="canonical" href="{BASE}">
<meta property="og:title" content="網站總覽">
<meta property="og:description" content="建立與維護的網站總覽，附各站簡介與每日狀態燈號。">
<meta property="og:url" content="{BASE}">
<meta property="og:type" content="website">
<style>{CSS}</style>
</head>
<body>
<header class="top"><div class="wrap">
<h1>網站總覽</h1>
<p>建立與維護的網站，以及合作夥伴維護、巡查中的網站，共 {len(sites)} 站。點任一張卡片即可在新分頁開啟該網站。</p>
<div class="stats"><span class="stat">更新時間：{stamp}（台北時間）</span><span class="stat"><span class="dot green"></span>正常 {counts['green']}</span><span class="stat"><span class="dot yellow"></span>注意 {counts['yellow']}</span><span class="stat"><span class="dot red"></span>異常 {counts['red']}</span></div>
</div></header>
<main class="wrap">
<div class="tools"><input id="q" type="search" placeholder="搜尋網站名稱、簡介或類別" aria-label="搜尋網站">
<button data-f="all" class="on">全部</button><button data-f="green">正常</button><button data-f="yellow">注意</button><button data-f="red">異常</button></div>
<nav class="jump"><a href="#grok">Grok Bot 維護</a><a href="#lianzhi">聯智網站</a><a href="#muse">Muse 維護</a><a href="#monitor">只監看</a></nav>
<p class="legend">燈號說明：綠燈＝正常；黃燈＝小問題（資料較久未更新、憑證提醒、缺少 GA 或廣告、回應慢、保留中）；紅燈＝打不開或重大錯誤（含 HTTPS 憑證失效）。狀態每天自動檢查更新。</p>
{body}
</main>
<footer><div class="wrap">
<div>維護：仁禾管理顧問</div>
<div class="ad">仁禾管理顧問<br>tommyliu2009@gmail.com<br>Line 帳號: tommyliu2009</div>
</div></footer>
<script>{JS}</script>
</body>
</html>
'''

# 只有內容（燈號、問題、資料日期、清單）改變時才更新「更新時間」，避免每天只因時間戳不同就提交
sig = json.dumps([[s['url'], s['name'], s['intro'], s['section'], s['category'], results[s['url']]['light'], results[s['url']]['notes'],
                   results[s['url']].get('updated'), results[s['url']].get('http'), results[s['url']].get('https_ok')] for s in sites], ensure_ascii=False)
idx = os.path.join(SITE, 'index.html')
if prev.get('sig') == sig and os.path.exists(idx):
    m = re.search(r'更新時間：([0-9-]+ [0-9:]+)', open(idx, encoding='utf8').read())
    if m: stamp = m.group(1); page = re.sub(r'更新時間：[^<（]+', '更新時間：' + stamp, page)
os.makedirs(SITE, exist_ok=True)
open(idx, 'w', encoding='utf8').write(page)
open(os.path.join(SITE, 'CNAME'), 'w').write(HOST + '\n')
open(os.path.join(SITE, 'robots.txt'), 'w').write(f'User-agent: *\nAllow: /\n\nSitemap: {BASE}sitemap.xml\n')
open(os.path.join(SITE, 'sitemap.xml'), 'w').write(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n  <url><loc>{BASE}</loc><lastmod>{TODAY.isoformat()}</lastmod></url>\n</urlset>\n')
llms = ['# 網站總覽', '', '> 建立與維護的網站總覽，附各站簡介。', '']
for sec in SECTIONS:
    ss = [s for s in sites if s['section'] == sec]
    if not ss: continue
    llms += [f'## {SEC_LABEL[sec]}', ''] + [f'- [{s["name"]}]({s["url"]})：{s["intro"]}' for s in ss] + ['']
llms += ['## 維護', '', '維護：仁禾管理顧問']
open(os.path.join(SITE, 'llms.txt'), 'w', encoding='utf8').write('\n'.join(llms) + '\n')
def stable(r):
    return {k: v for k, v in r.items() if k not in ('checked', 'secs')}
status = {'generated': stamp, 'counts': counts, 'sites': [dict(name=s['name'], url=s['url'], section=s['section'], **stable(results[s['url']])) for s in sites]}
sp = os.path.join(SITE, 'status.json')
if os.path.exists(sp):
    try:
        oldst = json.load(open(sp, encoding='utf8'))
        if oldst.get('sites') == status['sites'] and oldst.get('counts') == counts: status['generated'] = oldst.get('generated', stamp)
    except Exception: pass
json.dump(status, open(os.path.join(SITE, 'status.json'), 'w', encoding='utf8'), ensure_ascii=False, indent=1)
json.dump({'lights': {s['url']: results[s['url']]['light'] for s in sites}, 'listed': sorted(cur_urls),
           'discovered_unlisted': [r for r, _ in new_found] if disc is not None else prev.get('discovered_unlisted', []),
           'sig': sig},
          open(prev_path, 'w', encoding='utf8'), ensure_ascii=False, indent=1)

for s in sites:
    r = results[s['url']]
    print(f"{r['light']:6} {s['section']:7} {s['name']} {s['url']} HTTP {r.get('http')} https={'OK' if r.get('https_ok') else 'BAD'} 更新={r.get('updated')} {'；'.join(r['notes'])}")
print(f"合計 {len(sites)} 站：綠 {counts['green']}、黃 {counts['yellow']}、紅 {counts['red']}")
for n in notify: print(n)
