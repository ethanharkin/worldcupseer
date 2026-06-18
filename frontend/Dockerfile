# Frontend image — Next.js (build then start). In production the browser talks
# only to this origin; calls to /api/* are proxied server-side to the backend by
# the rewrite in next.config.mjs, so there is no CORS to configure.
FROM node:22-alpine AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Both of these must be set at BUILD time:
#  - NEXT_PUBLIC_API_BASE="" => the client uses relative /api/* paths (same origin).
#  - BACKEND_INTERNAL_URL    => Next bakes rewrites() into the build at build time
#    (it does NOT re-read next.config at runtime), so the /api/* proxy target has to
#    be present now or the proxy bakes empty and every /api call 404s.
ENV NEXT_PUBLIC_API_BASE="" \
    BACKEND_INTERNAL_URL="http://backend:8000"
RUN npm run build

FROM node:22-alpine AS run
WORKDIR /app
ENV NODE_ENV=production
# Where the server-side rewrite proxies /api/* (overridable in compose).
ENV BACKEND_INTERNAL_URL="http://backend:8000"

COPY --from=build /app/package.json ./package.json
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/.next ./.next
COPY --from=build /app/next.config.mjs ./next.config.mjs

EXPOSE 3000
CMD ["npm", "run", "start"]
