"""决定性实测：电源/地符号（NetFlag）本身能不能承载网名？

用户 2026-12-09 要求：「3V3 / +5V / VBUS / GND 现在都有 EDA 原生的电源符号和地符号的
线路就不用再加网络名了」。要落地这条，必须先证明「只放符号、导线不带 net」时
网表里该脚仍然拿到 3V3/GND 网名。

旧结论（Phase 13）说「符号不承载网名」，但那次探测（probe-flag10）里连**带 net 的
导线**也读出空网名 —— 说明探测本身有问题（很可能是裸 JS 用 points 字段 + 未走
生产路径），结论不可信。本次用**生产路径**（EdaWriter.add_wire + eng-sch-decorate.js
的 flag 分支）重测，并带对照组。

分组（每组一颗 0603 电容，左右脚各试一种）：
  A  左脚：wire(net=3V3) 无符号        → 对照：导线 net 是否生效
  B  右脚：wire(无net) + Power 3V3 符号 → 关键：符号是否承载网名
  C  左脚：wire(无net) + Ground GND 符号
  D  右脚：wire(net=VBUS) + Power VBUS 符号 → 符号与导线网名一致时是否冲突
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, '.')
from wish2board.config import Config
from wish2board.tools import EDAClient, ComponentLibrary
from wish2board.tools.session import BoardSession
from wish2board.tools.write import EdaWriter

cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, Path('C:/w2b-run/flagnet13'))
info = s.ensure_project('W2B-FlagNetProbe13')
print('project', info, flush=True)
w = EdaWriter(eda, s.session_id)
lib.session_id = s.session_id
time.sleep(2)

cands = lib.search('100nF 0603', limit=8).get('candidates') or []
c = [x for x in cands if str(x.get('lcsc_id')) == 'C56174830'] or cands
comp = lib.guard(str(c[0]['lcsc_id']))

# 四颗电容横排，间距 120mil，互不干扰
refs = {}
for i, ref in enumerate(('C1', 'C2', 'C3', 'C4')):
    x = 200 + i * 140
    res = w.place_component(s.project_uuid, s.schematic_name, s.page_name,
                            library_uuid=comp.library_uuid, name=comp.name,
                            x=x, y=600, designator=ref)
    s.placed.append({'primitiveId': res.get('primitiveId'), 'designator': ref,
                     'lcsc_id': 'C56174830', 'name': comp.name, 'x': x, 'y': 600})
    refs[ref] = res.get('primitiveId')
    print('placed', ref, res.get('primitiveId'), flush=True)

tbl = {r: s.pin_table(r)['pins'] for r in refs}


def pin(ref, side):
    return [p for p in tbl[ref] if str(p.get('side')).lower() == side][0]


ops = []
plan = []


def stub(ref, side, net, flag, length=30):
    p = pin(ref, side)
    px, py = float(p['x']), float(p['y'])
    ex = px - length if side == 'left' else px + length
    w.add_wire(s.project_uuid, s.schematic_name, s.page_name,
               [[px, py], [ex, py]], net=net)
    plan.append({'ref': ref, 'side': side, 'pin': str(p.get('pinNumber')),
                 'net': net, 'flag': flag, 'x': px, 'y': py, 'ex': ex})
    if flag:
        # 符号沿短桩方向朝外：left→Power 90 / Ground 270；right→Power 270 / Ground 90
        rot = ({'left': 90, 'right': 270}[side] if flag == 'Power'
               else {'left': 270, 'right': 90}[side])
        ops.append({'kind': 'flag', 'tag': f'{ref}.{side}',
                    'flagType': flag, 'net': flag_net, 'x': ex, 'y': py,
                    'rotation': rot})


# A: C1 左脚 wire(net=3V3) 无符号；右脚留空对照（后面打 X 不做，直接不连）
stub('C1', 'left', '3V3', None)
# B: C2 左脚 wire(无net) + Power 3V3
flag_net = '3V3'
stub('C2', 'left', None, 'Power')
# C: C3 左脚 wire(无net) + Ground GND
flag_net = 'GND'
stub('C3', 'left', None, 'Ground')
# D: C4 左脚 wire(net=VBUS) + Power VBUS
flag_net = 'VBUS'
stub('C4', 'left', 'VBUS', 'Power')

r = eda.run_js(s.session_id, Path('wish2board/tools/js/eng-sch-decorate.js'),
               {'projectUuid': s.project_uuid, 'schematicName': s.schematic_name,
                'pageName': s.page_name, 'ops': ops}, 150000)
v = r.get('value') if isinstance(r, dict) else r
if isinstance(v, str):
    v = json.loads(v)
print('decorate errors:', json.dumps(v.get('errors'), ensure_ascii=False)[:400], flush=True)

w.save_schematic()
w.open_project(s.project_uuid, document_uuid=s.page_uuid)
d = w.sch_drc()
print('DRC total', d.get('total'), json.dumps(d.get('counts'), ensure_ascii=False))
for e in (d.get('errors') or []):
    print('  ', e.get('type'), e.get('rule'), 'net=', e.get('net'),
          [p.get('name') for p in (e.get('primitives') or [])][:4])

nl = w.get_netlist()
nj = json.loads(nl if isinstance(nl, str) else nl['text'])
print('--- NETLIST pinInfoMap ---')
for comp2 in (nj.get('components') or {}).values():
    pr = comp2.get('props') or {}
    ref = str(pr.get('Designator') or pr.get('designator') or '?')
    print(ref, json.dumps({k: str((vv or {}).get('net') or '')
                           for k, vv in (comp2.get('pinInfoMap') or {}).items()},
                          ensure_ascii=False))
print('--- PLAN ---')
print(json.dumps(plan, ensure_ascii=False, indent=1))
