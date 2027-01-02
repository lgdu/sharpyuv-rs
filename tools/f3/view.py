# SPDX-License-Identifier: BSD-3-Clause
"""Build a standalone, offline view of already signed tables. No recomputation of decisions."""
from collections import defaultdict
import csv
from html import escape
from math import log2,ceil
from pathlib import Path
import sys

LABELS={'gain':'耗时降低','regression':'耗时增加','unconfirmed':'未复现','inconclusive':'证据不足'}
MODES={'serial':'单请求编码','duo':'双请求编码','rgb':'紧凑 RGB','bgra':'紧凑 BGRA',
       'pad':'非紧凑 BGRA','cwebp':'cwebp'}
PHASE={'warm':'稳态','first':'首次','two':'两请求跨度','process':'全进程'}


def read(folder,file):
    with (folder/(file+'.csv')).open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream))


def tag(row):
    return row['group'],row['key']


def group_name(k):
    return k.replace('x86_64','x86-64').replace('aarch64','AArch64').rsplit('-',1)[0]+' · '+k[-2:]


def pct(v):
    return f'{float(v):+.2f}%'


def chart(v,scale):
    # A symmetric interval on the log ratio axis represents [1/K, K].
    def x(log):
        return 130+122*log/scale
    radius=122*log2(1+int(v['threshold_ppm'])/1e6)/scale
    a,b=[x(log2(1+float(v[k+'_pct'])/100)) for k in ('main','repeat')]
    return f'''<svg width="260" height="34" viewBox="0 0 260 34" role="img" aria-label="两轮配对中位数与灰色噪声区间">
<path d="M8 17H252" stroke="#bcc7d2"/>
<rect x="{130-radius:.3f}" width="{2*radius:.3f}" y="3" height="28" fill="#dce5ed"/>
<path d="M130 2V32" stroke="#586677"/>
<circle cx="{a:.3f}" cy="11" r="4.8" fill="#036995"/>
<rect x="{b-4:.3f}" y="19" width="8" height="8" fill="#a54d15"/></svg>'''


def drill(info,points):
    parts=['<div class="scroll"><table><thead><tr>']
    for title in ['轮次','A 中位 ms','B 中位 ms','降低越界','增加越界','A 请求/s','B 请求/s',
                  'A 峰值 KiB','B 峰值 KiB','每侧输出字节']:
        parts.append('<th>'+title+'</th>')
    parts.append('</tr></thead><tbody>')
    for name,r in zip(('首轮','复测'),info,strict=True):
        values=[name,*[f"{float(r[p+'_median_ns'])/1e6:.5f}" for p in 'AB'],r['faster']+'/6',r['slower']+'/6',
                *[f"{float(r[p+'_requests_per_s']):,.2f}" for p in 'AB'],r['A_rss_kib'],r['B_rss_kib'],r['A_bytes']]
        parts.append('<tr>'+''.join('<td>'+v+'</td>' for v in values)+'</tr>')
    parts.append('</tbody></table></div>')
    for phase,desc in [('main','首轮'),('repeat','复测')]:
        values='　'.join(p['order']+' '+pct(p['change_pct']) for p in points if p['block']==phase)
        parts.append(f'<p><b>{desc}</b>　{values}</p>')
    return ''.join(parts)


def render(folder):
    verdicts=read(folder,'verdicts')
    pairs=defaultdict(list)
    cells=defaultdict(list)
    for r in read(folder,'pairs'):
        pairs[tag(r)].append(r)
    for r in read(folder,'cells'):
        cells[tag(r)].append(r)
    scale=ceil(max(abs(log2(1+float(v[k])/100)) for v in verdicts for k in ('main_pct','repeat_pct')))
    scale=max(1,scale,ceil(max(log2(1+int(v['threshold_ppm'])/1e6) for v in verdicts)))
    html=['''<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>M3 · Linux F3 配对计时</title>
<style>
*{box-sizing:border-box}body{font:15px/1.6 system-ui,sans-serif;font-variant-numeric:tabular-nums;color:#172d42;background:#f3f6f8;margin:0}
main{max-width:1200px;margin:auto;padding:24px}h1{line-height:1.2}p{margin:.5em 0}
nav{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:20px 0}
select,button{font:inherit;background:#fff;border:1px solid #9cabb9;border-radius:5px;padding:6px;color:inherit}
details,.scroll{background:white;border-bottom:1px solid #dce5ed}summary,.header{display:grid;align-items:center;grid-template-columns:38px 145px 1fr 260px 90px 90px 95px 95px;gap:4px;padding:9px 12px;text-align:right}
summary{cursor:pointer}summary:hover,details[open] summary{background:#eef6fd}
.header{background:#183750;color:white}.item{text-align:left}small{font-size:12px;display:block;color:#526372}
.gain{color:#007159}.regression{color:#a52b18}.unconfirmed{color:#9b530b}.inconclusive{color:#57657a}
aside{padding:6px 18px 16px;font-size:14px}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;text-align:right}td,th{padding:8px;white-space:nowrap}th{background:#eaf0f5}
@media(max-width:1020px){summary,.header{grid-template-columns:20px 1fr 1fr 1fr;gap:6px;font-size:13px}summary svg,.header .plot{display:none}.item{grid-column:span 2}}
</style><main><p>M3　／　P1 SDK　／　Linux · QEMU TCG</p>
<h1>同一输入，两轮 A/B 交替计时</h1>
<p>每轮六对。负值代表 B 耗时降低。至少五对与中位数严格同向越界，并在另一轮复现，才确认变化。主指标为单请求编码 kodim01 稳态。选择一行查看原始配对变化。</p>''']
    html.append(f'<p>图中灰带为各项 A/A 区间，竖线为耗时相同。横轴为 B/A 对数刻度，左端 1/{2**scale} 倍，右端 {2**scale} 倍。<b style="color:#036995">● 首轮</b>　<b style="color:#a54d15">■ 复测</b></p>')
    groups=sorted({r['group'] for r in verdicts},reverse=True)
    html.append('<nav><select id="group" aria-label="组合"><option value="">全部组合</option>')
    for k in groups:
        html.append(f'<option value="{k}">{group_name(k)}</option>')
    html.append('</select><select id="status" aria-label="结论"><option value="">所有判定</option>')
    for k,v in LABELS.items():
        html.append(f'<option value="{k}">{v}</option>')
    html.append('''</select><select id="scope" aria-label="入口"><option value="">全部指标</option>
<option value="primary">只看主指标</option><option value="encoding">所有编码</option>
<option value="direct">直接 C</option></select><button id="reset">重置</button><span id="count"></span></nav>
<div class="header"><span></span><span class="item">组合</span><span class="item">入口与样本</span>
<span class="plot" style="text-align:center">耗时降低　　│　　耗时增加</span><span>首轮</span><span>复测</span><span>上界 T</span><span>判定</span></div>''')
    ordered=sorted(verdicts,key=lambda r:(r['key']!='serial/kodim01/warm',r['group'],r['key']))
    for i,r in enumerate(ordered):
        group,key=tag(r)
        mode,sample,life=key.split('/')
        v=r['verdict']
        scope='direct' if mode in ('rgb','bgra','pad') else 'encoding'
        if key=='serial/kodim01/warm':
            scope+=' primary'
        title=MODES[mode]+' · '+sample
        html.append(f'''<details data-g="{group}" data-s="{v}" data-type="{scope}"><summary>
<span>＋</span><span class="item">{group_name(group)}</span><span class="item">{title}
<small>{PHASE[life]} · {escape(key)}</small></span>{chart(r,scale)}
<b>{pct(r['main_pct'])}</b><b>{pct(r['repeat_pct'])}</b><span>{int(r['threshold_ppm'])/1e4:.3f}%</span>
<strong class="{v}">{LABELS[v]}</strong></summary><aside>{drill(cells[tag(r)],pairs[tag(r)])}</aside></details>''')
    html.append('''<p>上界为 1 + T，下界为 1 / (1 + T)。每对使用同一槽位内的中位数。展开表格中的 A、B 耗时按各自有效计时区间汇总。双请求按两次请求跨度计。RSS 为进程峰值。小样本不报告尾部分位数。</p></main>
<script>
const all=[...document.querySelectorAll('details')],filters=[...document.querySelectorAll('select')];
function apply(){const [g,s,t]=filters.map(el=>el.value);let n=0;
for(const row of all){const d=row.dataset;row.hidden=!!((g&&g!==d.g)||(s&&s!==d.s)||(t&&!d.type.split(' ').includes(t)));if(!row.hidden)n++;}
document.getElementById('count').textContent=n+' / '+all.length+' 项';}
for(const f of filters)f.addEventListener('change',apply);
document.getElementById('reset').onclick=()=>{for(const f of filters)f.selectedIndex=0;for(const row of all)row.open=false;apply()};apply();
</script></html>''')
    return '\n'.join(html)


if __name__=='__main__':
    print(render(Path(sys.argv[1])))
