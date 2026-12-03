/** @type {import('next').NextConfig} */
const nextConfig = {
  // `standalone` gera um bundle autocontido em .next/standalone, ideal para a
  // imagem Docker (sem precisar copiar node_modules inteiro). Em dev/build
  // local continua funcionando normalmente.
  output: 'standalone',
  images: {
    remotePatterns: [
      { protocol: 'https', hostname: 'images.unsplash.com' },
      { protocol: 'http', hostname: 'localhost', port: '8000', pathname: '/media/**' },
      { protocol: 'http', hostname: '127.0.0.1', port: '8000', pathname: '/media/**' },
      { protocol: 'http', hostname: 'web', port: '8000', pathname: '/media/**' },
      { protocol: 'http', hostname: 'nginx', port: '80', pathname: '/media/**' },
    ],
  },
  async rewrites() {
    const api = (process.env.DJANGO_API_URL || 'http://localhost:8000').replace(/\/+$/, '');
    return [{ source: '/media/:path*', destination: `${api}/media/:path*` }];
  },
};

export default nextConfig;