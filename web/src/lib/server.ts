const API = process.env.API_URL ?? "http://127.0.0.1:8000";

/** Read from FastAPI while rendering on the server. Returns null when the item does not exist. */
export async function load<T>(path: string): Promise<T | null> {
  const response = await fetch(`${API}${path}`, { cache: "no-store" });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`The API answered ${response.status} for ${path}`);
  return response.json();
}
