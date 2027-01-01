FROM node:22-alpine AS base
WORKDIR /app

COPY apps/web/package.json apps/web/package-lock.json* ./
RUN npm install

ARG NEXT_PUBLIC_API_URL=https://admin.akainnovations.com/api/v1
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL

COPY apps/web ./
RUN npm run build

EXPOSE 3000
ENV NODE_ENV=production
CMD ["npm", "run", "start"]
