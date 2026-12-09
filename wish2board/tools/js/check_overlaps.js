// 元件重叠检查 —— 内建 sch_Document.checkComponentOverlaps（要求原理图页处于激活状态）。
// 返回 { pageUuid, checkedCount, overlaps:[{componentA,componentB,relation,intersection,
//        overlapWidth,overlapHeight}] }
const res = await eda.sch_Document.checkComponentOverlaps();
if (!res) throw new Error('checkComponentOverlaps 返回空');
const list = res.overlaps || [];
return {
  pageUuid: res.pageUuid,
  checkedCount: res.checkedCount,
  count: list.length,
  overlaps: list,
};
