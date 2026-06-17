import { fileURLToPath } from "node:url";
import { dirname } from "node:path";

const __dirname = dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Pin the workspace root — a stray lockfile in the home dir confuses inference.
  turbopack: {
    root: __dirname,
  },
  // In a deployed setup the frontend is the only exposed origin; proxy /api/* to
  // the backend server-side so there's no CORS and the client can use relative
  // URLs (NEXT_PUBLIC_API_BASE=""). Local dev leaves BACKEND_INTERNAL_URL unset,
  // so this is a no-op and the client hits the backend directly on :8000.
  async rewrites() {
    const backend = process.env.BACKEND_INTERNAL_URL;
    return backend
      ? [{ source: "/api/:path*", destination: `${backend}/api/:path*` }]
      : [];
  },
};

export default nextConfig;
