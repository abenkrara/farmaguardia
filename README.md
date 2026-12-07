# FarmaGuardia · App Móvil PWA (Coste 0 €)

Aplicación web progresiva (**PWA**) optimizada para móvil con arquitectura **Map-First + Bottom Sheet**, geolocalización GPS en tiempo real, cálculo de distancia exacta, enlaces nativos a Apple Maps / Google Maps y caché offline mediante Service Worker.

## Estructura del proyecto

```text
farmaguardia/
├── .github/workflows/update.yml   # Automatización diaria en GitHub Actions
├── scraper/
│   ├── scraper.py                 # Scraper con Playwright + caché OpenStreetMap
│   ├── coords_cache.json          # Caché geográfica de farmacias
│   └── requirements.txt           # Dependencias Python
├── public/
│   ├── index.html                 # Interfaz móvil completa (Leaflet + Tailwind)
│   ├── manifest.json              # Configuración PWA instalable
│   ├── sw.js                      # Service Worker (funcionamiento sin cobertura)
│   ├── icon-192.png / icon-512.png# Iconos de aplicación
│   └── data/guardias.json         # Datos de turnos diarios
├── vercel.json                    # Configuración automática para Vercel
└── netlify.toml                   # Configuración automática para Netlify
```

## Despliegue rápido en 3 pasos

1. **Sube este proyecto a un repositorio de GitHub.**
2. **Conecta el repositorio a Vercel o Netlify:**
   - Gracias a `vercel.json` y `netlify.toml`, detectarán automáticamente la carpeta `public/` sin tocar nada.
3. **Instálala en tu móvil:**
   - **iPhone (Safari):** Abre la URL → pulsa el botón **Compartir** → **Añadir a pantalla de inicio**.
   - **Android (Chrome):** Abre la URL → pulsa el menú `⋮` → **Instalar aplicación**.
