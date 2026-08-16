import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  // Pin the workspace root (multiple lockfiles exist above this dir).
  turbopack: {
    root: path.join(__dirname),
  },
  allowedDevOrigins: process.env.ALLOWED_DEV_ORIGIN ? [process.env.ALLOWED_DEV_ORIGIN] : [],
  // Optional same-origin proxy for sandbox previews and container deployments.
  // Production keeps using NEXT_PUBLIC_API_URL unless API_PROXY_TARGET is set.
  async rewrites() {
    const target = process.env.API_PROXY_TARGET?.replace(/\/$/, "");
    return target
      ? [{ source: "/api/:path*", destination: `${target}/:path*` }]
      : [];
  },
};

export default nextConfig;
