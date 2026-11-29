import type { NextConfig } from "next";

// Local-only: the browser reaches the read-only journal API (journal_api.py) through the same origin.
const config: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  devIndicators: false,
  rewrites: async () => [{ source: "/api/:path*", destination: `${process.env.JOURNAL_API ?? "http://127.0.0.1:8765"}/api/:path*` }],
};

export default config;
