"""Refresh the embedded job snapshot using the same parser as the dashboard."""
import concurrent.futures, datetime as dt, json, os, re, time
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
from JobView_Update import sites

page = Path('index.html')
head, rest = page.read_text(encoding='utf-8').split('<script id="seed" type="application/json">', 1)
raw, tail = rest.split('</script>', 1)
seed = json.loads(raw)
clock = dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
today = clock.date()
start = today - dt.timedelta(days=29)
topics = [s.strip() for s in Path('keywords.txt').read_text(encoding='utf-8').splitlines() if s.strip()][:5]
if not topics:
    raise ValueError('검색어가 없습니다.')
parser = 'function parse(i,h){' + tail.split('function parse(i,h){',1)[1].split('const read=',1)[0]
parser = 'const $=id=>' + tail.split('const $=id=>',1)[1].split('function parse(i,h){',1)[0] + parser
fixtures = os.environ.get('JOB_FIXTURES')
limits = [5,10,5]

def collect(i):
    found = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROME_PATH'),args=['--no-sandbox'] if fixtures else [])
        tab = browser.new_page()
        tab.route('**/*', lambda route: route.abort())
        tab.evaluate('()=>{'+parser+';window.extract=parse}')
        for word in topics:
            seen = set()
            for p in range(1,limits[i]+1):
                url = sites[i].format(quote(word),p)
                if i == 0:
                    url += '&recruitPageCount=100'
                elif i == 2:
                    url += f'&resultCnt=100&keywordWantedTitle=Y&regDateStdtParam={start:%Y%m%d}&regDateEndtParam={today:%Y%m%d}'
                try:
                    if fixtures:
                        html = (Path(fixtures)/(['0_a','1_','2_t'][i]+f'{p:02}')).read_text()
                    else:
                        time.sleep(2)
                        try:
                            response = urlopen(url,timeout=25)
                        except OSError as err:
                            import subprocess
                            print('재시도', i, word, p, str(err)[:170])
                            time.sleep(3)
                            import io
                            response = io.BytesIO(subprocess.check_output(['curl','--fail','--silent','--show-error','--location','--max-time','30','--proto','=https',url]))
                        with response:
                            html = response.read(12000000).decode('utf-8','replace')
                    rows = tab.evaluate('([i,h])=>extract(i,h)',[i,html])
                    if not rows or all(j['id'] in seen for j in rows):
                        print('목록 없음 또는 중복',i,word,p)
                        break
                    for job in rows:
                        seen.add(job['id'])
                        if word.casefold() in job['t'].casefold():
                            found[job['id']] = job
                    total = re.search(r'totalRecordCount\s*:\s*(\d+)', html) if i==2 else None
                    if total and p*100>=int(total[1]):
                        break
                except Exception as exc:
                    print('수집 오류',i,word,p,type(exc).__name__)
                    break
        browser.close()
    print('site',i,'matches',len(found))
    return found

with concurrent.futures.ThreadPoolExecutor(3) as pool:
    fresh = list(pool.map(collect,range(3)))
if not any(fresh):
    raise SystemExit('전체 사이트 수집 실패 · 기존 파일 유지')
for i, group in enumerate(fresh):
    if not group:
        print('::warning::기존 자료 유지', i)
        continue
    prior = {j['id']:j for j in seed['rows'][i] if j.get('date','')>=start.isoformat() or (not j.get('date') and j.get('lastSeen',seed['day'])>=start.isoformat())}
    for j in prior.values():
        if not j.get('date'):
            j.setdefault('lastSeen',seed['day'])
    for key, job in group.items():
        if not job.get('date'):
            job['date'] = prior.get(key,{}).get('date','')
            job['lastSeen'] = today.isoformat()
        prior[key] = job
    seed['rows'][i] = list(prior.values())
seed['missed'] = [i for i,group in enumerate(fresh) if not group]
seed.update(day=today.isoformat(),updated=clock.isoformat(timespec='minutes'),topics=topics,q=topics[0])
payload=json.dumps(seed,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
if 'seed.missed?.length' not in tail:
    tail=tail.replace(" $('dates').textContent=", """ if(!live&&seed.missed?.length)$('notice').textContent+=' 갱신 실패로 이전 자료 유지 · '+seed.missed.map(i=>names[i]).join(', ')
 $('dates').textContent=""")
result=head+'<script id="seed" type="application/json">'+payload+'</script>'+tail
Path('preview.html' if fixtures else 'index.html').write_text(result,encoding='utf-8')
