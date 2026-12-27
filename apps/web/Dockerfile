# Build stage — Node само тук; host машината не се нуждае от Node.js (ADR-002)
FROM node:22-alpine AS build
WORKDIR /app
# package-lock.json е ЗАДЪЛЖИТЕЛЕН: без него npm слага най-новите съвместими версии
# вътре в образа и билдът се проваля по начин, който не се вижда отвън (18.11).
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Версия на сглобката: часът идва от самия билд, commit-ът — от compose (ARG)
ARG MG_COMMIT=dev
RUN MG_BUILD="$(date -u +%Y-%m-%d\ %H:%M)" MG_COMMIT="$MG_COMMIT" npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
