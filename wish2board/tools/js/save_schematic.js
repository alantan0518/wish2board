// eda.save_schematic —— 保存原理图文档。
// 官方 autoRouting remarks：新建元件在 save() 前 getState_UniqueId() 可能返回空串，
// 网表键对不上 → 自动布线前必须先 save()。
// 返回: { saved }
const res = await eda.sch_Document.save();
return { saved: res === undefined ? true : res };
