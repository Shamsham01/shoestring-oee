# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM node:22.22.3-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.28.3-alpine
COPY nginx.conf /etc/nginx/nginx.conf
COPY nginx/app-locations.conf /etc/nginx/shoestring/app-locations.conf
COPY nginx-tls.conf.template /etc/nginx/tls-templates/nginx-tls.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
USER nginx
EXPOSE 8080 8443
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
