// 翻车 #11 二次探测：DEVICE_NOT_FOUND 能否靠换 libraryUuid / 附加字段救回？
const a = __CLI__.args;
const C = {
  name: 'MF1/8W-5.1KΩ±1%T52',
  libraryUuid: '0819f05c4eef4c71ace90d822a990e87',
  uuid: 'ceb1c4da8f434bae965b9dbc77f31ebb',
  symbolUuid: '79a1df6edcec491b8beffc85f3e3f6e9',
};
const tries = [
  { tag: 'orig', libraryUuid: C.libraryUuid },
  { tag: 'project', libraryUuid: 'project' },
  { tag: 'projectUuid', libraryUuid: a.projectId },
  { tag: '+deviceUuid', libraryUuid: C.libraryUuid, deviceUuid: C.uuid },
  { tag: '+symbolUuid', libraryUuid: C.libraryUuid, symbolUuid: C.symbolUuid },
  { tag: 'uuidAsName', libraryUuid: C.libraryUuid, overrideName: C.uuid },
  { tag: 'symbolUuidAsLib', libraryUuid: C.symbolUuid },
];
const out = [];
for (const t of tries) {
  const opts = {
    projectId: a.projectId, schematicName: 'Schematic1', pageName: 'P1',
    libraryUuid: t.libraryUuid, name: t.overrideName || C.name,
    x: 3000, y: 3000, designator: 'X_' + t.tag,
  };
  if (t.deviceUuid) opts.deviceUuid = t.deviceUuid;
  if (t.symbolUuid) opts.symbolUuid = t.symbolUuid;
  try {
    const res = await eda.sch_SourcePrimitiveComponent.add(opts);
    out.push({ tag: t.tag, res: JSON.stringify(res).slice(0, 300) });
  } catch (e) {
    out.push({ tag: t.tag, err: String(e).slice(0, 300) });
  }
}
// 顺带：查一下 lib_Device 有没有只读判断器件可否放置的接口
const api = [];
for (const k of Object.keys(eda.lib_Device || {})) api.push(k);
return { tries: out, libDeviceMethods: api };
