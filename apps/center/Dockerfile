# N&M Control Center UI — същата схема като apps/web: Node само в build стъпката
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json ./
RUN npm install --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html/center
COPY nginx.conf /etc/nginx/conf.d/default.conf
