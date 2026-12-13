export async function readBoundedRequestBody(
  request: Request,
  maxBytes: number
): Promise<{ ok: true; body: Buffer } | { ok: false; status: 400 | 413 }> {
  const reader = request.body?.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    if (reader) {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > maxBytes) {
          await reader.cancel();
          return { ok: false, status: 413 };
        }
        chunks.push(value);
      }
    }
  } catch {
    return { ok: false, status: 400 };
  } finally {
    reader?.releaseLock();
  }
  return { ok: true, body: Buffer.concat(chunks) };
}
