#!/usr/bin/env python3
"""build_home.py —— home.subsidyking.tw 總首頁產生器（仁禾資訊管理）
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
CATS = ['補助資源', '政策與政府情報', '政府標案', '新聞媒體', '金融與不動產', '勞動與法規', '課程與場地', '協會與公益', '品牌與電商', '好物網店中店', '社群粉專', '公司與保留站', '其他']  # 2026-12-27 分類細分
SEC_LABEL = {'grok': 'Grok Bot 維護', 'lianzhi': '聯智網站', 'claude': 'Claude 維護', 'muse': 'Muse 維護', 'monitor': '只監看', 'other': '其他已建網站'}
WHO_LABEL = {'grok': 'Grok Bot 維護', 'claude': 'Claude 維護', 'muse': 'Muse 維護', 'monitor': '只監看'}
SECTIONS = ['grok', 'lianzhi', 'claude', 'muse', 'monitor', 'other']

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
        if s.get('kind') == 'facebook' and code in (400, 403):
            yellow.append(f'HTTP {code}（Facebook 登入牆或限制存取，仍列入可及性巡檢）')
        else:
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
    # web26 的頁面另有手動來源的舊核對日；總覽改讀使用者要求顯示的「最新更新」。
    if body and host == 'web26.subsidyking.tw':
        m = re.search(r'<div class="updbar"><b>最新更新：\s*' + DATE_RE + r'(?:\s+(\d\d:\d\d))?', body)
        if m:
            try:
                latest = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                day = latest
                dstr = latest.isoformat() + (' ' + m.group(4) if m.group(4) else '')
                lab = '最新更新'
            except ValueError:
                pass
        # 最新更新日期也會在部分來源失敗時前進，因此另查本機紀錄，避免掩蓋失敗。
        try:
            base = '/workspace/esf/state/'
            def load(name):
                with open(base + name, encoding='utf8') as f:
                    return json.load(f)
            mon = load('monthly_ui.json')
            news = load('news.json')
            sources = load('sources_state.json')
            failed = (
                bool(mon.get('fails'))
                or any(v.get('fails') for v in (news.get('feeds') or {}).values())
                or any(v.get('fails') for v in sources.values())
            )
            pending = any(v.get('pending') for v in sources.values())
            if failed:
                yellow.append('部分官方資料抓取失敗')
            if pending:
                yellow.append('官方來源有變動待複核')
        except (OSError, ValueError, AttributeError, TypeError):
            pass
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
    show_host = host + (path if ('github.io' in host or 'sites.google.com' in host or 'facebook.com' in host or 'newgoods.com.tw' in host) else '')
    q = urlparse(s['url']).query
    if q and 'facebook.com' in host:
        show_host += '?' + q
    notes = ''
    if L != 'green' and r['notes']:
        notes = '\n<p class="note n-' + L + '">⚠ ' + esc('；'.join(r['notes'])) + '</p>'
    return f'''<article class="card l-{L}" data-light="{L}" data-cat="{esc(s['category'])}" data-href="{esc(s['url'])}">
<div class="ch"><span class="dot" title="{LIGHT_TXT[L]}" aria-label="狀態：{LIGHT_TXT[L]}"></span><h3><a href="{esc(s['url'])}" target="_blank" rel="noopener">{esc(s['name'])}</a></h3><a class="dom" href="{esc(s['url'])}" target="_blank" rel="noopener">{esc(show_host)}</a></div>
{notes}
</article>'''

def section_html(sec, title, desc):
    ss = [s for s in sites if s['section'] == sec]
    if not ss: return ''
    groups = []
    order = CATS + sorted({s['category'] for s in ss} - set(CATS))
    for c in order:
        g = [s for s in ss if s['category'] == c]
        if g: groups.append((c, g))
    out = [f'<section class="sec" id="{sec}"><h2>{esc(title)} <small>{len(ss)} 站</small></h2>']
    for c, g in groups:
        if c: out.append(f'<h3 class="cat">{esc(c)} <small>{len(g)} 站</small></h3>')
        out.append('<div class="grid">' + '\n'.join(card(s) for s in g) + '</div>')
    out.append('</section>')
    return '\n'.join(out)

counts = {k: sum(1 for s in sites if results[s['url']]['light'] == k) for k in ('green', 'yellow', 'red')}
stamp = NOW.strftime('%Y-%m-%d %H:%M')
short = stamp[5:].replace('-', '/')

CSS = '''
:root{--bg:#fbf5ec;--card:#fffaf3;--ink:#3b2618;--muted:#7a5a42;--amber:#d98a1f;--terra:#b5532a;--deep:#7a3418;--line:#ecd9c2;--red:#c0392b;--yellow:#e0a100;--green:#3a9a3a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:"Noto Sans TC","PingFang TC","Microsoft JhengHei",system-ui,sans-serif;font-size:13px;line-height:1.45}
a{color:var(--deep)}
.wrap{max-width:1320px;margin:0 auto;padding:0 14px}
header.top{background:linear-gradient(135deg,#c8642a,#e2a13a);color:#fff;padding:5px 0}
.hrow{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 12px}
header.top h1{margin:0;font-size:1.2rem;line-height:1.3}
.stats{display:inline-flex;flex-wrap:wrap;align-items:baseline;gap:0 10px;font-size:.78rem;opacity:.95}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;flex:none;box-shadow:0 0 0 1px rgba(0,0,0,.08)}
.stats .dot{margin-right:4px;vertical-align:-1px}
.l-green .dot,.dot.green{background:var(--green)}.l-yellow .dot,.dot.yellow{background:var(--yellow)}.l-red .dot,.dot.red{background:var(--red)}
.sec{margin:14px auto 0}.sec h2{color:var(--deep);border-left:4px solid var(--amber);padding-left:8px;margin:0 0 6px;font-size:1.05rem}.sec h2 small,.cat small{color:var(--muted);font-weight:normal;font-size:.8rem}
.cat{margin:8px 0 5px;color:var(--terra);font-size:.92rem}
.filters{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 0}
.filters button{font:inherit;font-size:.8rem;cursor:pointer;border:1px solid var(--line);background:var(--card);color:var(--deep);border-radius:999px;padding:3px 10px}
.filters button:hover{border-color:var(--amber)}
.filters button[aria-pressed="true"]{background:var(--terra);border-color:var(--terra);color:#fff}
.filters button:focus-visible{outline:2px solid var(--terra)}
.stats .lightbtn{font:inherit;color:inherit;background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.45);border-radius:999px;padding:0 7px 0 5px;margin:0;cursor:pointer;line-height:1.5;display:inline-flex;align-items:center;transition:background .15s,box-shadow .15s}
.stats .lightbtn:hover{background:rgba(255,255,255,.32)}
.stats .lightbtn[aria-pressed="true"]{background:#fff;color:var(--deep);border-color:#fff;box-shadow:0 0 0 2px rgba(122,52,24,.55);font-weight:bold}
.stats .lightbtn:focus-visible{outline:2px solid #fff;outline-offset:2px}
.lhint{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:10px 0 0;padding:6px 10px;border-radius:8px;background:#fff3df;border:1px solid var(--line);color:var(--deep);font-size:.82rem}
.lhint[hidden]{display:none}
.lhint button{font:inherit;font-size:.78rem;cursor:pointer;border:1px solid var(--terra);background:var(--terra);color:#fff;border-radius:999px;padding:2px 10px}
.card[hidden],.grid[hidden],.cat[hidden],.sec[hidden]{display:none}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.card{position:relative;cursor:pointer;background:var(--card);border:1px solid var(--line);border-left:4px solid var(--amber);border-radius:8px;padding:7px 9px}
.card.l-green{border-left-color:var(--green)}.card.l-red{border-left-color:var(--red)}.card.l-yellow{border-left-color:var(--yellow)}
.ch{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.ch h3{margin:0;font-size:.95rem}.ch h3 a{text-decoration:none}.ch h3 a::after{content:'';position:absolute;inset:0;border-radius:8px}.card:hover{box-shadow:0 2px 8px rgba(90,50,20,.16)}.dom{position:relative;z-index:1;margin-left:auto;font-size:.75rem;color:var(--muted);text-decoration:none;overflow-wrap:anywhere}.dom:hover{text-decoration:underline}.card a:focus-visible{outline:2px solid var(--terra)}
.intro{margin:3px 0 0;font-size:.8rem;color:#5a3d2a}
.note{margin:5px 0 0;font-size:.78rem;border-radius:6px;padding:3px 6px}
.n-yellow{background:#fdf1cf;color:#6d4c00}.n-red{background:#fbe0dc;color:#8a2419}
footer{margin-top:20px;background:#f3e4d0;border-top:3px solid var(--amber);padding:12px 0;color:var(--ink);font-size:.85rem}
footer .ad{margin-top:4px;line-height:1.6}
@media (max-width:1100px){.grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:800px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:520px){.grid{grid-template-columns:1fr}.wrap{padding:0 10px}.dom{margin-left:0}}
'''

body = '\n'.join([
    section_html('grok', 'Grok Bot 維護的網站', '每天自動更新與檢查的網站，依類別排列。'),
    section_html('lianzhi', '聯智網站', '聯智有限公司與第二大腦學院相關網站。'),
    section_html('claude', 'Claude 維護的網站', '由 Claude 建立與維護，這裡列出連結與狀態。'),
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
<header class="top" data-stamp="{stamp}"><div class="wrap hrow"><h1>網站總覽</h1><span class="stats"><span>更新 {short}</span><button type="button" class="lightbtn" data-light="green" aria-pressed="false" title="點擊只看正常站" aria-label="正常 {counts['green']} 站，點擊只看正常站"><span class="dot green"></span>{counts['green']}</button><button type="button" class="lightbtn" data-light="yellow" aria-pressed="false" title="點擊只看注意站" aria-label="注意 {counts['yellow']} 站，點擊只看注意站"><span class="dot yellow"></span>{counts['yellow']}</button><button type="button" class="lightbtn" data-light="red" aria-pressed="false" title="點擊只看異常站" aria-label="異常 {counts['red']} 站，點擊只看異常站"><span class="dot red"></span>{counts['red']}</button></span></div></header>
<main class="wrap">
<nav class="filters" aria-label="依分類篩選網站"><button type="button" data-filter="*" aria-pressed="true">全部 <small>{len(sites)}</small></button>{''.join(f'<button type="button" data-filter="{esc(c)}" aria-pressed="false">{esc(c)} <small>{sum(1 for s in sites if s["category"] == c)}</small></button>' for c in CATS if any(s['category'] == c for s in sites))}</nav>
<p class="lhint" id="lhint" role="status" aria-live="polite" hidden><span class="lhint-txt"></span><button type="button" class="lhint-clear">顯示全部</button></p>
{body}
</main>
<script>
(function(){{
  var bar=document.querySelector('.filters'); if(!bar) return;
  var lights=[].slice.call(document.querySelectorAll('.stats .lightbtn'));
  var hint=document.getElementById('lhint');
  var cat='*', light='';
  var LTXT={{green:'正常',yellow:'注意',red:'異常'}};
  function apply(){{
    bar.querySelectorAll('button').forEach(function(b){{b.setAttribute('aria-pressed', b.dataset.filter===cat ? 'true' : 'false');}});
    lights.forEach(function(b){{b.setAttribute('aria-pressed', b.dataset.light===light ? 'true' : 'false');}});
    var n=0;
    document.querySelectorAll('.card').forEach(function(c){{
      var ok=(cat==='*' || c.dataset.cat===cat) && (!light || c.dataset.light===light);
      c.hidden=!ok; if(ok) n++;
    }});
    document.querySelectorAll('.grid').forEach(function(g){{
      var any=[].some.call(g.querySelectorAll('.card'), function(c){{return !c.hidden;}});
      g.hidden=!any;
      var h=g.previousElementSibling;
      if(h && h.classList.contains('cat')) h.hidden=!any;
    }});
    document.querySelectorAll('.sec').forEach(function(sec){{
      sec.hidden=![].some.call(sec.querySelectorAll('.card'), function(c){{return !c.hidden;}});
    }});
    if(hint){{
      hint.hidden=!light;
      if(light){{
        var catName=cat==='*' ? '' : '（分類：'+cat+'）';
        hint.querySelector('.lhint-txt').textContent='目前只顯示「'+LTXT[light]+'」燈號的站點'+catName+'，共 '+n+' 站。再點一次同一燈號，或按「顯示全部」可恢復。';
      }}
    }}
  }}
  function showAll(){{cat='*'; light=''; apply();}}
  bar.addEventListener('click', function(e){{
    var b=e.target.closest('button'); if(!b) return;
    cat=b.dataset.filter;
    if(cat==='*') light='';
    apply();
  }});
  lights.forEach(function(b){{
    b.addEventListener('click', function(){{
      var L=b.dataset.light;
      if(light===L){{ light=''; cat='*'; }}
      else {{ light=L; cat='*'; }}
      apply();
    }});
  }});
  if(hint) hint.querySelector('.lhint-clear').addEventListener('click', showAll);
}})();
</script>
<footer><div class="wrap">
<div>維護：仁禾資訊管理</div>
<div class="ad">仁禾資訊管理<br><a href="mailto:tommyliu2009@gmail.com">tommyliu2009@gmail.com</a><br>Line 帳號: tommyliu2009</div>
</div></footer>
</body>
</html>
'''

# 只有內容（燈號、問題、資料日期、清單）改變時才更新「更新時間」，避免每天只因時間戳不同就提交
sig = json.dumps([[s['url'], s['name'], s['intro'], s['section'], s['category'], results[s['url']]['light'], results[s['url']]['notes'],
                   results[s['url']].get('updated'), results[s['url']].get('http'), results[s['url']].get('https_ok')] for s in sites], ensure_ascii=False)
idx = os.path.join(SITE, 'index.html')
if prev.get('sig') == sig and os.path.exists(idx):
    old_html = open(idx, encoding='utf8').read()
    m = re.search(r'data-stamp="([0-9-]+ [0-9:]+)"', old_html) or re.search(r'更新時間：([0-9-]+ [0-9:]+)', old_html)
    if m:
        stamp = m.group(1); short = stamp[5:].replace('-', '/')
        page = re.sub(r'data-stamp="[^"]*"', 'data-stamp="' + stamp + '"', page)
        page = re.sub(r'<span>更新 [^<]*</span>', '<span>更新 ' + short + '</span>', page)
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
llms += ['## 維護', '', '維護：仁禾資訊管理']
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
