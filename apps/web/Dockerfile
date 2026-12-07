FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY tsconfig.json vite.config.ts ./
COPY src ./src
RUN npm run build
ENV NODE_ENV=production HOST=0.0.0.0 PORT=3000
USER node
CMD ["./node_modules/.bin/srvx", "serve", "./dist/server/server.js", "--static=/app/dist/client", "--host=0.0.0.0", "--port=3000"]
