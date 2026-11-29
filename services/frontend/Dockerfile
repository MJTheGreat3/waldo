# syntax=docker/dockerfile:1
ARG NODE_IMAGE=node:24.22.3-alpine3.24

# Install dependencies exactly as locked
FROM ${NODE_IMAGE} AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund

# Type check and unit tests; CI builds this target and fails on errors
FROM deps AS test
COPY . .
RUN npm run typecheck && npm test

# Production bundle, with the version stamped into the page
FROM deps AS build
ARG APP_VERSION=dev
ENV VITE_APP_VERSION=${APP_VERSION}
COPY . .
RUN npm run build

# Serve as a non-root nginx
FROM nginxinc/nginx-unprivileged:1.31.7-alpine3.24
# Apply Alpine security fixes released after the base image was built.
USER 0
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY security-headers.conf /etc/nginx/security-headers.conf
COPY --from=build /app/dist/ /usr/share/nginx/html/
# nginx-unprivileged already runs as nginx (uid 101); stated so scanners can see it.
USER 101
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD ["wget", "-q", "--spider", "http://127.0.0.1:8080/healthz"]
