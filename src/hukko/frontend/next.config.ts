import type { NextConfig } from "next";

// The Django API runs next to Next.js; the browser only ever talks to one origin,
// so JWT calls need no CORS and OAuth callbacks keep their registered URLs.
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8001";

const nextConfig: NextConfig = {
  async rewrites() {
    return {
      // The marketing landing and legal pages stay the existing site's files (served by Django).
      beforeFiles: [
        { source: "/", destination: `${backend}/` },
        { source: "/:page(privacy|terms|refund|data-deletion)", destination: `${backend}/:page` },
        { source: "/static/:path*", destination: `${backend}/static/:path*` },
      ],
      afterFiles: [
        { source: "/api/:path*", destination: `${backend}/api/:path*` },
        { source: "/oauth/:path*", destination: `${backend}/oauth/:path*` },
        { source: "/media/:path*", destination: `${backend}/media/:path*` },
        { source: "/health", destination: `${backend}/health` },
      ],
      fallback: [],
    };
  },
  async redirects() {
    return [{ source: "/app", destination: "/studio", permanent: false }];   // the old cabinet address
  },
  skipTrailingSlashRedirect: true,
};

export default nextConfig;
