#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Read-only HTML presentation of the verified x86-64 results."""
import csv
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import sys


def render(root):
    receipt = json.loads((root/'receipt.json').read_bytes())
    first = root/'first'
    if receipt['architecture'] != 'x86_64' or receipt['differences']:
        raise ValueError('requires a verified x86-64 report')
    for name, digest in receipt['replay'].items():
        if sha256((first/name).read_bytes()).hexdigest() != digest:
            raise ValueError(name)
    with (first/'verdicts.csv').open() as f:
        rows = {(r['grade'],r['key']):r for r in csv.DictReader(f)}
    grades = ('D1','D2','S1')
    state = dict(gain='确认收益', unconfirmed='单轮触发', inconclusive='未越界',
                 regression='持续退化')
    def number(r,k):
        return format(float(r[k+'_pct']),'+.2f')+'%'

    def table(keys):
        parts = ['<table><thead><tr><th>组合 / 指标<th>A/A 上界<th>首轮<th>复测<th>判定</tr></thead><tbody>']
        for g,k in keys:
            r = rows[g,k]
            parts.append(f"""<tr><th>{g} <code>{escape(k)}</code></th>
                <td>{int(r['threshold_ppm'])/10000:.2f}%</td>
                <td>{number(r,'main')}</td><td>{number(r,'repeat')}</td>
                <td class="{r['verdict']}">{state[r['verdict']]}</td></tr>""")
        return '<div class="scroll">'+''.join(parts)+'</tbody></table></div>'

    def graph(g):
        pics = sorted(k for grade,k in rows if g==grade and k.startswith('photo/') and 'all26' not in k)
        if len(pics)!=26:
            raise ValueError('incomplete photo list')
        parts = []
        for k in pics:
            r = rows[g,k]
            main, repeat = (float(r[s+'_pct']) for s in ('main','repeat'))
            if not (-100 < main < 0 and -100 < repeat < 0):
                raise ValueError('savings plot requires reductions in both blocks')
            parts.append(f"""<div class="plot"><code>{escape(k.split('/')[1])}</code>
              <div><div class="main" style="width:{-main}%"></div>
              <div class="repeat" style="width:{-repeat}%"></div></div>
              <span>{-main:.2f}%</span><span>{-repeat:.2f}%</span>
              <span class="{r['verdict']}">{state[r['verdict']]}</span></div>""")
        return '<details><summary>'+g+' · 逐图节省的时间</summary>'+''.join(parts)+'</details>'

    yield """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>SharpYUV · 原生 F3</title>
    <style>
    body{max-width:960px;margin:auto;padding:4vw;background:#f6f7f4;color:#182f34;
    font:16px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}
    h1{font-size:clamp(26px,4vw,42px);line-height:1.3;margin:.45em 0}
    h2{margin:1.65em 0 .4em;font-size:1.22em}
    header{border-top:5px solid #177468;padding-top:1em}
    small,footer{color:#42565e}footer{font-size:13px;margin-top:3em;overflow-wrap:anywhere}
    .scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;background:white}
    th,td{border-bottom:1px solid #dde4e1;text-align:right;padding:.55em .9em}
    th:first-child{text-align:left}thead{background:#e1e9e4}code{font-weight:normal}
    .gain{color:#00634b}.unconfirmed,.regression{color:#a64612}.inconclusive{color:#596575}
    summary{cursor:pointer;font-weight:bold;padding:.6em 0}details{border-bottom:1px solid #d0dad6}
    .plot{display:grid;grid-template-columns:6em 1fr 4.5em 4.5em 5.2em;gap:.4em;align-items:center;
    text-align:right;font-size:clamp(11px,1.6vw,15px);margin:.35em 0}
    .plot code{text-align:left}.main,.repeat{height:6px;background:#0d7865;margin:2px 0}
    .repeat{background:#395fc1}b{color:#0d7865}i{font-style:normal;color:#395fc1}
    </style><header><small>SHARPYUV-RS　/　M3　/　LINUX　·　P1　·　F3</small>
    <h1>26 张照片的原生 WebP 编码耗时</h1>
    <p>x86-64 三组均确认收益。AArch64 结果见双架构汇总。</p>
    </header><h2>两轮主指标</h2>
    <p>表中负值表示节省。先对每对的 26 张照片取等权几何平均，再取六对的中位数。
    两轮均须有至少五对严格越过各自的噪声门槛。节省方向采用上界的倒数。</p>"""
    yield table((g,'photo/all26/warm') for g in grades)
    yield """<p><b>■ 首轮</b>　<i>■ 复测</i>　展开查看节省比例，条形全宽为 100%。
    单图波动可能大于整组。未越界表示两轮都未达判据。</p>"""
    for g in grades:
        yield graph(g)
    yield """<h2>历史五项退化跟踪</h2><p>原生 x86-64 实测四项。
    AArch64 D1 的 cwebp/scan3/process 单独汇总。D2 小图命令行两轮均变慢，噪声过大，
    无法排除退化。D1 小图命令行另有一次触发，复测未确认。</p>"""
    yield table([(g,'serial/scan3/warm') for g in grades]+[('D2','cwebp/scan3/process')])
    yield """<h2>全部 181 项</h2><p>Intel Xeon Platinum 8573C，Linux 6.18.64，共享主机。
    libwebp 1.6.0，Sharp 开启，Q=75，method=4，单线程。计时分开报告 WebPEncode 与 cwebp 全进程。</p>"""
    for g in grades:
        yield '<details><summary>'+g+' · 分项判据与结果</summary>'
        yield table(sorted(k for k in rows if k[0]==g))
        yield '</details>'
    yield '<footer>独立重放　'+escape(receipt['run'])+'<br>原始清单　'+receipt['manifest']+'</footer></html>'


if __name__=='__main__':
    print('\n'.join(render(Path(sys.argv[1]))))
