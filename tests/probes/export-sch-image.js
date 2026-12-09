// export-sch-image.js —— 把当前原理图页导出为 PNG / SVG 图片。
// args: { fileName, fileTypes?, object?, outDir?, theme?, maxBytes? }
// 实测路线（2026-12-09）：
//   eda.sch_ManufactureData.getExportDocumentFile(name, 'PNG'|'SVG', params, object)
//   返回 File；沙箱无 require('fs')，内容用 arrayBuffer → btoa 分段回传；
//   同时尝试 sys_FileSystem.saveFileToFileSystem 直接落盘（需外部交互权限）。
const a = __CLI__.args || {};
const out = { ok: true };

// 1. 当前文档上下文（确认停在原理图页，而不是 PCB）
try {
  out.currentDoc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
} catch (e) {
  out.currentDocError = String(e);
}

async function pack(file) {
  if (!file) return { file: null, hint: 'getExportDocumentFile 返回 undefined（文档未激活或该类型不受支持）' };
  const meta = { name: file.name, size: file.size, type: file.type };
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  meta.bytes = bytes.length;

  // 1) 直接落盘（若权限允许，最省事）
  if (a.outDir) {
    try {
      const sep = '\\';
      const uri = String(a.outDir).replace(/[\\/]+$/, '') + sep + meta.name;
      const ok = await eda.sys_FileSystem.saveFileToFileSystem(uri, file);
      meta.saved = ok;
      meta.uri = uri;
    } catch (e) {
      meta.saveError = String(e);
    }
  }
  // 2) b64 回传（体积小才传，避免 CLI JSON 过大被截断）
  const limit = a.maxBytes || 900000;
  if (bytes.length <= limit) {
    let binary = '';
    const chunk = 8192;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    meta.b64 = btoa(binary);
  } else {
    meta.b64Skipped = bytes.length;
  }
  return meta;
}

out.apiPresent = typeof (eda.sch_ManufactureData && eda.sch_ManufactureData.getExportDocumentFile) === 'function';
for (const ft of (a.fileTypes || ['PNG', 'SVG'])) {
  try {
    const f = await eda.sch_ManufactureData.getExportDocumentFile(
      a.fileName || 'W2B-CurrentSense-1209-112438',
      ft,
      { theme: a.theme || 'Black on White', lineWidth: 'Always 1px' },
      a.object || 'Current Schematic Page'
    );
    out[ft] = await pack(f);
  } catch (e) {
    out[ft] = { error: String(e) };
  }
}
return out;
