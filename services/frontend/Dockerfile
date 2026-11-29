# Stage 1: stamp the build version into the page
FROM alpine:3.24 AS build
ARG APP_VERSION=dev
WORKDIR /src
COPY public/ ./public/
RUN sed -i "s/__VERSION__/${APP_VERSION}/g" public/index.html

# Stage 2: serve as a non-root nginx
FROM nginxinc/nginx-unprivileged:1.31.7-alpine3.24
# Apply Alpine security fixes released after the base image was built.
USER 0
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/public/ /usr/share/nginx/html/
# nginx-unprivileged already runs as nginx (uid 101); stated so scanners can see it.
USER 101
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD ["wget", "-q", "--spider", "http://127.0.0.1:8080/healthz"]
