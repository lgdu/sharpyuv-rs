#!/usr/bin/env python3
"""Produce a self-contained photo explorer from the replayed CSVs."""
import csv
import json
from pathlib import Path
import sys

folder = Path(sys.argv[1])
summary = json.loads((folder/'results.json').read_text())
with (folder/'standalone.csv').open() as f:
    single = {r['name']:r for r in csv.DictReader(f) if r['matrix'] == 'WebP'}
with (folder/'encoding.csv').open() as f:
    rows = list(csv.DictReader(f))
for row in rows:
    c = single[row['name']]
    for name in ('width','height','speedup','passes'):
        row[name] = c[name]
with (folder/"bridge.csv").open() as f:
    bridge = [r for r in csv.DictReader(f) if r["mode"] == "serial"]
data = json.dumps(dict(summary=summary, photos=rows, bridge=bridge), ensure_ascii=True).replace('<', '\\u003c')
print(r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SharpYUV · 从转换到编码</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f6;color:#122e38;
font:16px/1.65 system-ui,"Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}
main{width:min(1050px,94%);margin:2.6em auto}h1{font-size:clamp(28px,4.3vw,49px);line-height:1.3;margin:.35em 0}
h2{font-size:21px;margin:0 0 12px}p{margin:8px 0 14px}
aside,small,.muted{color:#49636c;font-size:14px}.top{color:#00675e;font-weight:700;letter-spacing:.08em}
section{padding:clamp(15px,3vw,32px);border:1px solid #d7e1e2;background:white;border-radius:16px;margin:20px 0}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.grid>div{border-left:3px solid #079785;padding:3px 14px;background:#f0f9f7;border-radius:4px}
strong{font-size:clamp(23px,3.4vw,34px);display:block;line-height:1.55;color:#00534b}
select,button{font:inherit;background:white;color:inherit;border:1px solid #b7c8cc;border-radius:7px;padding:4px 8px;cursor:pointer}
button:hover,button:focus,select:focus{outline:2px solid #0e897b}
.controls{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:14px 0}
.line{display:grid;grid-template-columns:76px 1fr 95px;gap:12px;align-items:center;margin:12px 0;font-size:15px}
.track{height:23px;border-radius:4px;background:#e7edf0;overflow:hidden}.bar{height:100%;background:#294f6a}
.teal{background:#058572}.num{text-align:right;font-weight:650}
.sep{margin:24px 0 14px;border-top:1px solid #dce6e8;padding-top:18px}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right}
th,td{padding:10px 14px;border-bottom:1px solid #e1e8ea}th{font-size:14px;color:#49636c}
td:first-child,th:first-child{text-align:left}td button{padding:0;border:0;background:transparent;color:#00665b;text-decoration:underline}
tr.selected{background:#e7f6f2}tr:hover{background:#eff6f8}small{display:block}code{overflow-wrap:anywhere}
@media(max-width:640px){.grid{grid-template-columns:1fr}.grid>div{display:flex;align-items:center;
justify-content:space-between;font-size:14px}.line{grid-template-columns:56px 1fr 85px;gap:6px;font-size:14px}}
</style>
<main>
<div class="top">SHARPYUV-RS　/　M3　/　LINUX x86-64</div>
<h1>转换省下的时间，有多少留给了 WebP？</h1>
<p>26 张照片，单线程，Q=75，method=4，启用 Sharp。每次编码都重新导入像素。A 使用上游库，B 只替换 SharpYUV。</p>
<section>
<h2>同批照片的三个测量范围</h2>
<div class="grid">
<div>独立转换 · WebP 矩阵<strong id="single"></strong></div>
<div>编码内转换 · 另测<strong id="nested"></strong></div>
<div>完整 WebPEncode · 两轮<strong id="total"></strong></div>
</div>
<p id="explain"></p>
<aside>每图等权。加速比取几何平均。分段来自单独的诊断程序，计时程序没有链接分段包装器。当前宿主机对照不改变正式 F3 判定。</aside>
</section>
<section id="detail">
<h2>逐图查看</h2>
<div class="controls"><label>照片 <select id="pick"></select></label>
<label>轮次 <select id="phase"><option value="main">首轮</option><option value="repeat">复测</option></select></label>
<span id="dims" class="muted"></span></div>
<div id="breakdown"></div>
<p id="foot" class="muted"></p>
</section>
<section>
<h2>换执行环境的影响</h2>
<p>原样复用上轮 S1 程序、输入和请求顺序。表中是完整 WebPEncode 的配对耗时变化，负数表示省时。</p>
<div class="scroll"><table><thead><tr><th>输入</th><th>QEMU 首轮</th><th>QEMU 复测</th><th>原生首轮</th><th>原生复测</th></tr></thead>
<tbody id="bridge"></tbody></table></div>
<p class="muted">运行环境还包括内核、调度和 CPU 模型。现有数据不能单独量化指令翻译的影响。小图在原生环境下的变化落在 A/A 波动内。</p>
</section>
<section><h2>26 张照片的配对耗时</h2>
<p class="muted">点击照片名查看细节。节省比例按 6 对 B/A 的中位数计算。A/A 一列为同图 6 对上游对照的最大对称偏差。</p>
<div class="scroll"><table><thead><tr><th>照片</th><th>独立转换</th><th>A 转换占比</th><th>首轮节省</th><th>复测节省</th><th>A/A</th></tr></thead>
<tbody id="all"></tbody></table></div></section>
<aside>原始数据清单 SHA-256　<code id="seal"></code></aside>
</main>
<script>
const bundle=__DATA__, {summary:s,photos:p,bridge}=bundle, e=s.encode;
const el=id=>document.getElementById(id), put=(id,value)=>{el(id).textContent=value};
const pct=x=>(100*x).toFixed(1)+'%', speed=x=>Number(x).toFixed(2)+'×', ms=x=>(x/1e6).toFixed(2)+' ms';
put('seal',s.manifest);
put('single',speed(s.layers['WebP/photos'].speedup));
put('nested',speed(e.nested_speedup));
put('total',speed(e.main.speedup)+' / '+speed(e.repeat.speedup));
put('explain','上游转换占比中位数为 '+pct(e.fractions.A.median)+'，换库后降至 '+pct(e.fractions.B.median)+
    '。按逐图转换占比估算，若其他步骤耗时不变，编码可省 '+pct(1-e.predicted_ratio)+'。实际两轮分别省 '+pct(e.main.saved)+' 和 '+pct(e.repeat.saved)+'。');
function bars(label,a,b) {
  const scale=Math.max(a,b);
  return '<div class="sep"><b>'+label+'</b></div>'+[a,b].map((v,i)=>
    '<div class="line"><span>'+(i?'B · P1':'A · 上游')+'</span><div class="track"><div class="bar '+(i?'teal':'')+
    '" style="width:'+(100*v/scale)+'%"></div></div><span class="num">'+ms(v)+'</span></div>').join('');
}
function show() {
  const r=p[Number(el('pick').value)], t=el('phase').value;
  put('dims',r.width+' × '+r.height+'　·　'+Number(r.size).toLocaleString('zh-CN')+' 字节　·　A/B 位流一致');
  el('breakdown').innerHTML=bars('转换耗时　'+speed(r.conversion_speedup)+'　·　独立分段测量',r.A_conversion_ns,r.B_conversion_ns)+
    bars('完整编码耗时　节省 '+pct(1-r[t+'_median'])+'　·　未插入分段计时',r[t+'_A_ns'],r[t+'_B_ns']);
  put('foot','两组条形图分别以各自的较大值为满格。每根条标注各组耗时中位数。节省比例由成对样本计算。上游转换占比 '+pct(r.A_fraction)+
      '，P1 转换占比 '+pct(r.B_fraction)+'。此轮 6 对中有 '+r[t+'_faster']+' 对的收益超过 A/A 波动范围。');
  [...el('all').rows].forEach((tr,i)=>tr.classList.toggle('selected',p[i]===r));
}
p.forEach((r,i)=>{
  el('pick').add(new Option(r.name,i));
  const tr=el('all').insertRow();
  const button=document.createElement('button');button.textContent=r.name;
  button.onclick=()=>{el('pick').value=String(i);show();el('detail').scrollIntoView()};
  tr.insertCell().appendChild(button);
  for(const v of [speed(r.speedup),pct(r.A_fraction),pct(1-r.main_median),pct(1-r.repeat_median),pct(r.aa_max)]) tr.insertCell().textContent=v;
});
for(const name of ['kodim01','scan3']){
  const tr=el('bridge').insertRow();
  tr.insertCell().textContent=name==='scan3'?'scan3 · 22×18':'kodim01 · 768×512';
  for(const env of ['QEMU','native'])for(const phase of ['main','repeat']){
    const v=Number(bridge.find(r=>r.environment===env&&r.block===phase&&r.sample===name).paired_delta_pct);
    tr.insertCell().textContent=(v>0?'+':'')+v.toFixed(2)+'%';
  }
}
el('pick').value=String(p.findIndex(r=>r.name==='kodim01'));
el('pick').onchange=el('phase').onchange=show;show();
</script></html>""".replace('__DATA__',data))
