const a = __CLI__.args;
const out = {};
for (const kw of a.keywords) {
  const r = await eda.lib_Device.search(kw, undefined, undefined, undefined, 10, 1);
  out[kw] = Array.isArray(r) ? r.map(x => ({
    lcsc: x.supplierId, name: x.name, lib: x.libraryUuid,
    fp: x.footprintName || (x.footprint && x.footprint.name)
  })) : String(r);
}
return out;
