# ==============================================================================
# Dockerfile para APInyc PostGIS Gemini (Optimizado para VM)
# Base: Node.js 20 sobre Alpine Linux
# ==============================================================================

FROM node:20-alpine AS base

# Instalar utilidades requeridas para healthcheck
RUN apk add --no-cache curl

# Directorio de trabajo
WORKDIR /usr/src/app

# Variables de entorno por defecto en el contenedor
ENV NODE_ENV=production
ENV PORT=3000

# Copiar manifiestos de dependencias
COPY package*.json ./

# Instalar dependencias de producción limpiamente
RUN npm ci --only=production --ignore-scripts && npm cache clean --force

# Copiar el código fuente y especificación Swagger
COPY src/ ./src/
COPY swagger.yaml ./

# Asignar permisos al usuario no privilegiado 'node' incluido en la imagen base
RUN chown -R node:node /usr/src/app

# Ejecutar como usuario no-root por seguridad
USER node

# Exponer el puerto configurado
EXPOSE 3000

# Verificación de salud del contenedor (Healthcheck)
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD curl -f http://localhost:3000/health || exit 1

# Comando de arranque del servicio
CMD ["node", "src/app.js"]
