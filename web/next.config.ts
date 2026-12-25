import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // The browser only talks to this server, which passes API calls on to FastAPI.
  async rewrites() {
    const api = process.env.API_URL ?? "http://127.0.0.1:8000";
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
  // The local language model can stay silent for over 30 seconds, the default limit.
  experimental: { proxyTimeout: 300_000 },
};

export default nextConfig;
