// Send big phone videos in pieces (Cloudflare rejects bodies over 100 MB), resuming
// from the server's offset after a dropped connection.
import { ApiError, api, request } from "./api";

type Start = { id: string; piece: number };

export async function uploadFile(file: File, onProgress: (sent: number) => void): Promise<string> {
  const { id, piece } = await api<Start>("/api/uploads", { method: "POST", body: { name: file.name, size: file.size } });
  let offset = 0;
  let failures = 0;
  while (offset < file.size) {
    const res = await request(`/api/uploads/${id}?offset=${offset}`, {
      method: "PUT",
      headers: { "Content-Type": "application/octet-stream" },
      body: file.slice(offset, offset + piece),
    }).catch(() => null);
    if (res?.ok) {
      offset = (await res.json()).offset;
      failures = 0;
      onProgress(offset);
      continue;
    }
    if (res?.status === 409) {          // the server has a different amount: continue from there
      offset = (await res.json()).offset;
      continue;
    }
    if (res && res.status < 500) throw new ApiError(res.status, await res.json().catch(() => ({})));
    if (++failures > 5) throw new Error("Связь прерывается — проверьте интернет и попробуйте ещё раз");
    await new Promise((r) => setTimeout(r, 1000 * failures));
  }
  return id;
}
