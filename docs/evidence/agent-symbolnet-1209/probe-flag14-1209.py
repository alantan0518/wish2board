"""决定性验证 2：符号承载的网名，与导线 net 承载的同名网，是否同一个网络？

probe-flag13 已证明「只放符号、导线不带 net」→ 网表该脚网名仍是 3V3/GND。
但用户要求「有符号的线不再加网名」，前提是符号网与导线同名网**必须并成同一网络**，
否则电源网会分裂成两个孤岛，功能闭环直接崩。

用 Protel2 网表（按网络分组的文本）验证同网：
  C1 左脚：wire(net=3V3) 无符号          —— 导线派
  C2 左脚：wire(无net) + Power 3V3       —— 符号派
  C3 左脚：wire(无net) + Power 3V3       —— 符号派（两颗符号之间）
  C4 左脚：wire(net=3V3) + Power 3V3     —— 混合派
  C5 左脚：wire(net=GND) 无符号
  C6 左脚：wire(无net) + Ground GND
期望：3V3 分组里同时出现 C1/C2/C3/C4；GND 分组里同时出现 C5/C6。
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
s = BoardSession(eda, Path('C:/w2b-run/flagnet14b'))
info = s.ensure_project('W2B-FlagNetProbe14b')
print('project', info, flush=True)
w = EdaWriter(eda, s.session_id)
lib.session_id = s.session_id
time.sleep(2)

cands = lib.search('100nF 0603', limit=8).get('candidates') or []
c = [x for x in cands if str(x.get('lcsc_id')) == 'C56174830'] or cands
comp = lib.guard(str(c[0]['lcsc_id']))

refs = {}
for i, ref in enumerate(('C1', 'C2', 'C3', 'C4', 'C5', 'C6')):
    x = 160 + i * 150
    res = w.place_component(s.project_uuid, s.schematic_name, s.page_name,
                            library_uuid=comp.library_uuid, name=comp.name,
                            x=x, y=600, designator=ref)
    s.placed.append({'primitiveId': res.get('primitiveId'), 'designator': ref,
                     'lcsc_id': 'C56174830', 'name': comp.name, 'x': x, 'y': 600})
    refs[ref] = res.get('primitiveId')

tbl = {r: s.pin_table(r)['pins'] for r in refs}


def pin(ref, side):
    return [p for p in tbl[ref] if str(p.get('side')).lower() == side][0]


ops = []
plan = []


def stub(ref, side, net, flag, flag_net=None, length=30):
    p = pin(ref, side)
    px, py = float(p['x']), float(p['y'])
    ex = px - length if side == 'left' else px + length
    w.add_wire(s.project_uuid, s.schematic_name, s.page_name,
               [[px, py], [ex, py]], net=net)
    plan.append({'ref': ref, 'pin': str(p.get('pinNumber')), 'wire_net': net,
                 'flag': flag, 'flag_net': flag_net})
    if flag:
        rot = ({'left': 90, 'right': 270}[side] if flag == 'Power'
               else {'left': 270, 'right': 90}[side])
        ops.append({'kind': 'flag', 'tag': f'{ref}.{side}', 'flagType': flag,
                    'net': flag_net, 'x': ex, 'y': py, 'rotation': rot})


stub('C1', 'left', '3V3', None)
stub('C2', 'left', None, 'Power', '3V3')
stub('C3', 'left', None, 'Power', '3V3')
stub('C4', 'left', '3V3', 'Power', '3V3')
stub('C5', 'left', 'GND', None)
stub('C6', 'left', None, 'Ground', 'GND')

r = eda.run_js(s.session_id, Path('wish2board/tools/js/eng-sch-decorate.js'),
               {'projectUuid': s.project_uuid, 'schematicName': s.schematic_name,
                'pageName': s.page_name, 'ops': ops}, 150000)
v = r.get('value') if isinstance(r, dict) else r
if isinstance(v, str):
    v = json.loads(v)
print('decorate errors:', json.dumps(v.get('errors'), ensure_ascii=False)[:300], flush=True)

w.save_schematic()
w.open_project(s.project_uuid, document_uuid=s.page_uuid)
d = w.sch_drc()
print('DRC total', d.get('total'), json.dumps(d.get('counts'), ensure_ascii=False))
for e in (d.get('errors') or []):
    print('  ', e.get('type'), e.get('rule'), 'net=', e.get('net'),
          [p.get('name') for p in (e.get('primitives') or [])][:6])

print('--- Protel2 网表（按网络分组）---')
print(w.get_netlist('Protel2'))
print('--- PLAN ---')
print(json.dumps(plan, ensure_ascii=False))
