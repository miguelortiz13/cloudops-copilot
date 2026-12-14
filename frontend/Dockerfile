# syntax=docker/dockerfile:1
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Las variables VITE_* se resuelven en tiempo de compilacion.
ARG VITE_API_URL=http://localhost:8000
ARG VITE_USER_DISPLAY_NAME=Operador
# Inicio de sesión con Entra ID (valores públicos: salen de `terraform output`). Vacíos = panel sin login (local).
ARG VITE_AZURE_AD_CLIENT_ID=
ARG VITE_AZURE_AD_TENANT_ID=
ARG VITE_API_SCOPE=
# Marca del inicio de sesión (vacías = valores por defecto).
ARG VITE_APP_NAME=
ARG VITE_ORG_NAME=
ARG VITE_LOGIN_TAGLINE=
ENV VITE_APP_NAME=$VITE_APP_NAME VITE_ORG_NAME=$VITE_ORG_NAME VITE_LOGIN_TAGLINE=$VITE_LOGIN_TAGLINE
ENV VITE_API_URL=$VITE_API_URL VITE_USER_DISPLAY_NAME=$VITE_USER_DISPLAY_NAME \
    VITE_AZURE_AD_CLIENT_ID=$VITE_AZURE_AD_CLIENT_ID VITE_AZURE_AD_TENANT_ID=$VITE_AZURE_AD_TENANT_ID VITE_API_SCOPE=$VITE_API_SCOPE
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
