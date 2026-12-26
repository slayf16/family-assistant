FROM node:22.24.0-bookworm-slim

WORKDIR /home/node
USER node
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY --chown=node:node index.html tsconfig.json vite.config.ts ./
COPY --chown=node:node src/ ./src/
CMD ["npm", "run", "dev"]
