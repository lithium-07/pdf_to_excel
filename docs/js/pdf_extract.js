/**
 * Thin PDF.js text-stream extractor that works identically in Browser and Node.js.
 * Returns top-down normalized coordinates (x0, y0, x1, str) in exact PDF content-stream order.
 */

/**
 * Extract all pages' stream-ordered text items from a PDF Uint8Array / ArrayBuffer.
 * @param {Uint8Array | ArrayBuffer} bytes
 * @param {string} fileName
 * @param {object} pdfjsLib - loaded pdfjs-dist module
 */
export async function extractPdfPages(bytes, fileName, pdfjsLib) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const loadingTask = pdfjsLib.getDocument({ data, verbosity: 0 });
  const doc = await loadingTask.promise;

  let creator = "";
  let producer = "";
  try {
    const meta = await doc.getMetadata();
    creator = meta?.info?.Creator || "";
    producer = meta?.info?.Producer || "";
  } catch {
    // Ignore metadata errors on non-standard PDFs
  }

  const pages = [];
  for (let p = 1; p <= doc.numPages; p++) {
    const page = await doc.getPage(p);
    const vp = page.getViewport({ scale: 1.0 });
    const tc = await page.getTextContent();
    const items = [];
    const textParts = [];

    for (const raw of tc.items) {
      if (!("str" in raw)) continue;
      const str = raw.str.trim();
      if (!str) continue;
      const x0 = raw.transform[4];
      const y0 = vp.height - raw.transform[5];
      const width = raw.width || 0;
      const x1 = x0 + width;
      items.push({ x0, y0, x1, str });
      textParts.push(str);
    }

    pages.push({
      pageNumber: p,
      width: vp.width,
      height: vp.height,
      items,
      fullText: textParts.join("\n"),
    });
  }

  await loadingTask.destroy();

  return {
    fileName,
    totalPages: pages.length,
    creator,
    producer,
    pages,
  };
}
