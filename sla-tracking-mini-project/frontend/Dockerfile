# syntax=docker/dockerfile:1
# Multi-stage image for the React ticket UI.
# The build is static; the runtime image is nginx serving dist/ and proxying
# API calls to the backend service.

# ---------------------------------------------------------------------------
# Stage 1: build the production bundle
# ---------------------------------------------------------------------------
FROM node:24-alpine AS builder

WORKDIR /app

# Dependencies come from the committed lockfile. Dev dependencies are required
# here because the build runs tsc and vite.
COPY package.json package-lock.json ./
RUN npm ci

# The backend has no /api prefix, so the UI talks to a same-origin /api prefix
# that nginx strips before forwarding. Override the build arg to point the
# bundle at a different base URL (for example http://localhost:8000).
ARG VITE_API_URL=/api
ENV VITE_API_URL=${VITE_API_URL}

COPY tsconfig.json tsconfig.app.json tsconfig.node.json vite.config.ts index.html ./
COPY public ./public
COPY src ./src

RUN npm run build

# ---------------------------------------------------------------------------
# Stage 2: nginx runtime (non-root, port 8080)
# ---------------------------------------------------------------------------
FROM nginx:1.29-alpine AS runtime

COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=builder /app/dist /usr/share/nginx/html

# An unprivileged master process cannot use the default /var temp paths.
RUN mkdir -p /tmp/client_body /tmp/proxy /tmp/fastcgi /tmp/uwsgi /tmp/scgi \
    && chown -R nginx:nginx /tmp/client_body /tmp/proxy /tmp/fastcgi /tmp/uwsgi /tmp/scgi

USER nginx

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
