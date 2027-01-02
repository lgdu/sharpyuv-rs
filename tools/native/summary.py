#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Compare the six original P1 campaigns without pooling times or thresholds."""
import csv
from collections import Counter
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import sys

PRIMARY = 'photo/all26/warm'
GROUPS = {'D1':70, 'D2':70, 'S1':41}
PHOTOS = ['gallery1','gallery5'] + ['kodim%02d'%i for i in range(1,25)]
SAMPLES = '278f8a3252d676f1c91db8664b48b72892dcc248e6c8666ba469bcd4fe7e0026'
SDK = {'x86_64':'bbee5d89b23d0abc73652d164b9091b6a94a44d98cd5dfb49d7d2160fb1bd8d2',
       'aarch64':'6a0f644d195e4f77a778faa86397b4e1b5f0e62525ea9811562037c369d590e6'}
WATCH = {('x86_64',g,'serial/scan3/warm') for g in GROUPS} | {
    ('x86_64','D2','cwebp/scan3/process'), ('aarch64','D1','cwebp/scan3/process')}
TEXT = dict(gain='确认收益', regression='持续退化', unconfirmed='单轮触发', inconclusive='未达判据')


def check(ok, why):
    if not ok:
        raise ValueError(why)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def campaign(arch, root):
    receipt = read(root/'receipt.json')
    first = root/'first'
    check(receipt['architecture']==arch and receipt['checked']==GROUPS and
          receipt['differences']==[] and receipt['first']==receipt['replay'], 'receipt')
    check(set(receipt['first'])=={p.name for p in first.iterdir()}, 'inventory')
    for name,h in receipt['first'].items():
        check(digest(first/name)==h, 'report changed '+name)
    report = read(first/'report.json')
    lock = read(root/'lock.json')
    check(report['architecture']==arch and report['sdk']==SDK[arch] and
          report['seal']['manifest']==receipt['manifest'] and
          report['seal']['lock']==receipt['lock']==digest(root/'lock.json') and
          receipt['approval']==lock['approval']==digest(root/'approval.json') and
          report['policy']==lock['policy'] and lock['primary']==PRIMARY and
          lock['samples']==SAMPLES, 'campaign identity')
    check(set(report['prior_watch'])=={g+'/'+k for a,g,k in WATCH if a==arch}, 'watch list')
    rows = {}
    with (first/'verdicts.csv').open() as f:
        for r in csv.DictReader(f):
            grade,key = r['grade'],r['key']
            uid = (arch,grade,key)
            check(uid not in rows and int(r['threshold_ppm'])==lock['groups'][grade]['limits'][key],
                  'duplicate or incorrect limit')
            rows[uid] = dict(arch=arch,**r,prior_watch=int(uid in WATCH),run=receipt['run'])
    for g,n in GROUPS.items():
        items = {k:r for (a,grade,k),r in rows.items() if grade==g}
        check(len(items)==n and {k for k in items if k.startswith('photo/')}==
              {'photo/'+p+'/warm' for p in PHOTOS}|{PRIMARY}, 'photo coverage')
        result = report['groups'][g]
        check(Counter(r['verdict'] for r in items.values())==result['counts']
              and items[PRIMARY]['verdict']==result['primary']['verdict'], 'verdict counts')
    return lock['policy'], rows


def table(items):
    parts = ['<div><table><thead><tr><th>Linux<th>组合<th>入口与样本<th>A/A 上界<th>首轮<th>复测<th>判定</tr></thead><tbody>']
    for r in items:
        name = r['arch'].replace('x86_64','x86-64').replace('aarch64','AArch64')
        state = r['verdict']
        parts.append(f"""<tr><td>{name}<td>{r['grade']}<td><code>{escape(r['key'])}</code>
            <td>{int(r['threshold_ppm'])/10000:.2f}%<td>{float(r['main_pct']):+.2f}%
            <td>{float(r['repeat_pct']):+.2f}%<td class="{state}">{TEXT[state]}</tr>""")
    return ''.join(parts)+'</tbody></table></div>'


def build(x86, arm, out):
    a,x = campaign('x86_64',x86)
    b,y = campaign('aarch64',arm)
    check(a==b and {k[1:] for k in x}=={k[1:] for k in y}, 'policy or coverage mismatch')
    rows = x|y
    check(WATCH <= rows.keys(), 'missing previous regression')
    primary = [r for r in rows.values() if r['key']==PRIMARY]
    watch = [r for r in rows.values() if r['prior_watch']]
    out.mkdir()
    for filename,items in [('all',rows.values()), ('primary',primary), ('watch',watch)]:
        with (out/(filename+'.csv')).open('x',newline='') as f:
            w = csv.DictWriter(f,fieldnames=primary[0].keys())
            w.writeheader()
            w.writerows(items)
    html = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>SharpYUV · Linux 原生 F3</title>
    <style>
    body{max-width:1020px;margin:auto;padding:4vw;background:#f5f7f4;color:#18313a;
    font:16px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}
    h1{font-size:clamp(24px,4vw,38px);line-height:1.25}h2{font-size:21px;margin-top:1.7em}
    header{border-top:5px solid #147668;padding-top:1em}small{color:#435960}
    div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;background:white}
    th,td{border-bottom:1px solid #e1e5e6;text-align:right;padding:.5em .7em}
    th:nth-child(-n+3),td:nth-child(-n+3){text-align:left}thead{background:#e1ebea}
    summary{cursor:pointer;font-weight:bold;padding:.7em 0}details{border-bottom:1px solid #d0dad6}
    .gain{color:#006554}.unconfirmed{color:#985208}.regression{color:#b12317;font-weight:bold}
    .inconclusive{color:#596575}code{font-size:.9em}
    </style><header><small>SHARPYUV-RS　/　P1　/　M3　/　LINUX</small>
    <h1>26 张照片的原生 WebP 编码耗时</h1>
    <p>每个架构、组合及指标按本机的 A/A 单独定界。负值表示耗时减少。
    每轮六对，至少五对和中位数严格越过同一方向的边界，两轮都满足才确认。节省方向按倒数判定。</p>
    </header><h2>六组 WebPEncode 主指标</h2><p>每对先对 26 张图的耗时比做等权几何平均，再取六对的中位数。
    有损 Q=75，method=4，Sharp 开启，单线程。每次重新导入，预热和导入在计时区间外。</p>""",
    table(primary),'<h2>历史五项持续退化的原生复测</h2>',table(watch),
    '<p>命令行包括启动、装载、读写和退出。未达判据不能排除风险。旧测量仅用于确定跟踪项。</p>']
    flags = [r for r in rows.values() if 'regression-retest' in (r['main'],r['repeat'])]
    if flags:
        html.extend(['<h2>任一轮触发退化的指标</h2>',table(flags)])
    html.append('<h2>分组查看全部 362 项</h2>')
    for arch in SDK:
        for g in GROUPS:
            group = [r for (a,grade,k),r in rows.items() if a==arch and grade==g]
            gains = sum(r['verdict']=='gain' for r in group)
            regressions = sum(r['verdict']=='regression' for r in group)
            html.extend([f'<details><summary>{arch}　{g}　·　{gains} 项收益，{regressions} 项持续退化</summary>',
                         table(group),'<small>'+escape(group[0]['run'])+'</small></details>'])
    (out/'native.html').write_text('\n'.join(html)+'</html>\n')


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
