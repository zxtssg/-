ARG NODE_BASE_IMAGE=public.ecr.aws/docker/library/node:22-alpine
ARG NGINX_BASE_IMAGE=public.ecr.aws/docker/library/nginx:1.27-alpine
FROM ${NODE_BASE_IMAGE} AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build
FROM ${NGINX_BASE_IMAGE}
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
