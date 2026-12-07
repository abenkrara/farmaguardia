import json
import os
import re
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

CACHE_PATH = "scraper/coords_cache.json"
OUTPUT_PATH = "public/data/guardias.json"
DEBUG_HTML_PATH = "scraper/debug_last_run.html"
MUNICIPIOS_OBJETIVO = ["Chiva", "Cheste", "Buñol", "Godelleta", "Aldaia"]
FUENTES = [
    ("Consejo General de Farmacéuticos", "https://www.farmaceuticos.com/farmacias-de-guardia/"),
    ("MICOF Valencia", "https://www.micof.es/guardias"),
]


def cargar_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def limpiar_telefono(raw_tel):
    digitos = re.sub(r"\D", "", raw_tel or "")
    return digitos[-9:] if len(digitos) >= 9 else digitos


def geocodificar(direccion, municipio, cache):
    clave = f"{direccion}, {municipio}".lower().strip()
    if clave in cache:
        return cache[clave]

    try:
        resp = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={
                "q": f"{direccion}, {municipio}, Valencia, España",
                "format": "json",
                "limit": 1,
            },
            headers={"User-Agent": "FarmaGuardiaApp/1.0 (contacto@farmaguardia.local)"},
            timeout=10,
        ).json()
        # Respetar límite de uso gratuito de OpenStreetMap (1 req/seg)
        time.sleep(1.1)

        if resp:
            coords = {"lat": float(resp[0]["lat"]), "lng": float(resp[0]["lon"])}
            cache[clave] = coords
            return coords
    except Exception as exc:
        print(f"Error geocodificando {clave}: {exc}")

    return None


def extraer_desde_html(html, municipio, cache, offset_id=0):
    soup = BeautifulSoup(html, "html.parser")
    encontradas = []

    for idx, fila in enumerate(soup.select("table tbody tr")):
        celdas = [td.get_text(" ", strip=True) for td in fila.find_all("td")]
        if len(celdas) < 4:
            continue

        nombre, direccion, telefono, horario = celdas[:4]
        if not nombre or not direccion or not horario:
            continue

        coords = geocodificar(direccion, municipio, cache)
        if not coords:
            continue

        es_24h = (
            "24" in horario
            or "09:00 - 09:00" in horario
            or "nocturna" in horario.lower()
        )
        encontradas.append({
            "id": f"{municipio.lower()}-{offset_id + idx + 1}",
            "nombre": nombre,
            "direccion": direccion,
            "municipio": municipio,
            "telefono": limpiar_telefono(telefono),
            "apertura": "09:00",
            "cierre": "09:00" if es_24h else "22:00",
            "es24h": es_24h,
            "timbreNocturno": es_24h,
            "lat": coords["lat"],
            "lng": coords["lng"],
            "servicios": ["Guardia 24h", "Timbre nocturno"] if es_24h else ["Turno diurno"],
            "notas": f"Horario oficial publicado: {horario}",
        })

    return encontradas


def buscar_en_url(page, nombre_fuente, url, cache):
    resultados = []
    print(f"Probando fuente: {nombre_fuente} ({url})")
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(1500)
    print(f"Página cargada: {page.url} | Título: {page.title()}")

    if "anti-ddos" in page.title().lower() or "firewall" in page.title().lower():
        print(f"{nombre_fuente}: el sitio muestra una página de protección; no se intentará sortearla.")
        return resultados

    for municipio in MUNICIPIOS_OBJETIVO:
        contextos = [page] + list(page.frames)
        for indice_contexto, contexto in enumerate(contextos):
            try:
                input_loc = contexto.locator(
                    "input[name*='localidad' i], input[name*='municipio' i], "
                    "input[placeholder*='localidad' i], input[placeholder*='municipio' i], "
                    "input[placeholder*='población' i], input[type='search']"
                ).first
                if input_loc.count() == 0 or not input_loc.is_visible():
                    continue

                submit_loc = contexto.locator(
                    "button[type='submit'], input[type='submit'], button:has-text('Buscar')"
                ).first
                print(
                    f"{nombre_fuente}/{municipio}: formulario encontrado "
                    f"en contexto {indice_contexto}; botones={submit_loc.count()}"
                )
                input_loc.fill(municipio)
                if submit_loc.count() > 0 and submit_loc.is_visible():
                    submit_loc.click()
                else:
                    input_loc.press("Enter")
                page.wait_for_timeout(1500)

                html = contexto.content()
                nuevas = extraer_desde_html(html, municipio, cache, len(resultados))
                print(f"{nombre_fuente}/{municipio}: filas válidas={len(nuevas)}")
                if nuevas:
                    resultados.extend(nuevas)
                    break
            except Exception as exc:
                print(
                    f"Error buscando {municipio} en {nombre_fuente}, "
                    f"contexto {indice_contexto}: {exc}"
                )

        if resultados:
            break

    if not resultados:
        print(f"{nombre_fuente}: no se extrajeron resultados.")
    return resultados


def ejecutar_scraping():
    cache = cargar_json(CACHE_PATH, {})
    farmacias_extraidas = []
    endpoints_detectados = set()
    fuente_exitosa = None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        def on_response(response):
            content_type = response.headers.get("content-type", "").lower()
            palabras_clave = ("guardia", "farmacia", "turno", "oficina")
            if "application/json" in content_type and any(
                palabra in response.url.lower() for palabra in palabras_clave
            ):
                endpoint = response.url.split("?", 1)[0].split("#", 1)[0]
                endpoints_detectados.add(endpoint)

        page.on("response", on_response)

        try:
            for nombre_fuente, url in FUENTES:
                try:
                    resultados = buscar_en_url(
                        page, nombre_fuente, url, cache
                    )
                except Exception as exc:
                    print(f"Fallo accediendo a {nombre_fuente}: {exc}")
                    resultados = []
                if resultados:
                    farmacias_extraidas = resultados
                    fuente_exitosa = nombre_fuente
                    break
        except Exception as exc:
            print(f"Error durante scraping: {exc}")
        finally:
            if not farmacias_extraidas:
                with open(DEBUG_HTML_PATH, "w", encoding="utf-8") as f:
                    f.write(page.content())
                print(f"Sin farmacias extraídas. HTML de diagnóstico guardado en {DEBUG_HTML_PATH}.")
            browser.close()

    if endpoints_detectados:
        print("Endpoints JSON detectados:", sorted(endpoints_detectados))
    else:
        print("No se detectaron endpoints JSON relacionados con guardias.")

    # Protección: solo sobrescribir guardias.json si se extrajeron datos válidos
    if farmacias_extraidas:
        salida = {
            "actualizado": datetime.now().astimezone().isoformat(),
            "fuente": fuente_exitosa,
            "farmacias": farmacias_extraidas
        }
        os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
        with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
            json.dump(salida, f, ensure_ascii=False, indent=2)
        print(f"OK: {len(farmacias_extraidas)} farmacias actualizadas desde {fuente_exitosa}.")
    else:
        print("Sin cambios nuevos: se conservan los datos anteriores en guardias.json.")

    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    ejecutar_scraping()
