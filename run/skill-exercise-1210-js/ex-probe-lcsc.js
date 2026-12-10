const out = {};
try { out.byId = await eda.lib_Device.getByLcscIds('C5123583'); }
catch (e) { out.byIdErr = String(e); }
for (const kw of ['C5123583', 'HoAR0603-1/10W-1KR', 'CSA0603X7R103K251JT', 'C269704']) {
  try {
    const r = await eda.lib_Device.search(kw, undefined, undefined, undefined, 5, 1);
    out['s:' + kw] = Array.isArray(r) ? r.map(x => ({ lcsc: x.supplierId, name: x.name, lib: x.libraryUuid })) : String(r);
  } catch (e) { out['s:' + kw] = String(e); }
}
return out;
