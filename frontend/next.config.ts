import type { NextConfig } from "next";

const config: NextConfig = {
  devIndicators: false,
  rewrites: async () => [{ source: "/api/:path*", destination: `http://127.0.0.1:${process.env.API_PORT ?? 8321}/api/:path*` }],
};
export default config;
