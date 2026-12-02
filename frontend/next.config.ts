import type { NextConfig } from "next";

const backendUrl = process.env.BACKEND_URL || "http://backend:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  async rewrites() {
    return [
      {
        source: "/backend-api/:path*",
        destination: `${backendUrl}/api/:path*`,
      },
      {
        source: "/pdfs/:path*",
        destination: `${backendUrl}/pdfs/:path*`,
      },
    ];
  },
};

export default nextConfig;
