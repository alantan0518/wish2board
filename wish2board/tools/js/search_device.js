// eda.search_device —— 立创商城实查（防幻觉白名单数据源）。
// args: { key, pageSize?, page? }
// 返回: { items: [{name, uuid, supplierId, libraryUuid, symbolUuid?}] }
// 实测教训：search 为模糊搜索，可能返回社区伪编号（C99xxxxxxx）——
// 白名单入库前由 Python 侧过滤伪编号（lib.py 负责）。
const a = __CLI__.args;
const results = await eda.lib_Device.search(a.key, undefined, undefined, undefined, a.pageSize || 10, a.page || 1);
if (!Array.isArray(results)) throw new Error('search 返回非数组: ' + JSON.stringify(results));
return {
  items: results.map(r => ({
    name: r.name,
    uuid: r.uuid,
    supplierId: r.supplierId,
    libraryUuid: r.libraryUuid,
    symbolUuid: r.symbolUuid || (r.symbol && r.symbol.uuid),
    symbolLibraryUuid: (r.symbol && r.symbol.libraryUuid) || r.libraryUuid,
    footprintUuid: r.footprintUuid || (r.footprint && r.footprint.uuid),
    footprintName: r.footprintName || (r.footprint && r.footprint.name),
    description: r.description,
  })),
};
