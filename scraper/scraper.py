import json
import os
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

CACHE_PATH = "scraper/coords_cache.json"
OUTPUT_PATH = "public/data/guardias.json"
MUNICIPIOS_OBJETIVO = ["Chiva", "Cheste", "Buñol", "Godelleta", "Aldaia"]


def cargar_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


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


def ejecutar_scraping():
    cache = cargar_json(CACHE_PATH, {})
    datos_previos = cargar_json(OUTPUT_PATH, {"farmacias": []})
    farmacias_extraidas = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        try:
            # URL del buscador oficial del Colegio de Farmacéuticos (adaptar según provincia)
            page.goto("https://www.micof.es/guardias", wait_until="networkidle", timeout=25000)

            for municipio in MUNICIPIOS_OBJETIVO:
                # Adaptar selectores CSS al formulario web del COF correspondiente
                input_loc = page.locator("input[name='localidad'], input[placeholder*='Localidad']").first
                if input_loc.count() == 0:
                    continue

                input_loc.fill(municipio)
                page.locator("button[type='submit']").first.click()
                page.wait_for_timeout(1500)

                soup = BeautifulSoup(page.content(), "html.parser")
                for idx, fila in enumerate(soup.select("table tbody tr")):
                    celdas = [td.get_text(strip=True) for td in fila.find_all("td")]
                    if len(celdas) < 4:
                        continue

                    nombre, direccion, telefono, horario = celdas[0], celdas[1], celdas[2], celdas[3]
                    coords = geocodificar(direccion, municipio, cache)
                    if not coords:
                        continue

                    es_24h = "24" in horario or "09:00 - 09:00" in horario
                    farmacias_extraidas.append({
                        "id": f"{municipio.lower()}-{idx+1}",
                        "nombre": nombre,
                        "direccion": direccion,
                        "municipio": municipio,
                        "telefono": telefono.replace(" ", ""),
                        "apertura": "09:00",
                        "cierre": "09:00" if es_24h else "22:00",
                        "es24h": es_24h,
                        "timbreNocturno": es_24h,
                        "lat": coords["lat"],
                        "lng": coords["lng"],
                        "servicios": ["Guardia 24h", "Timbre nocturno"] if es_24h else ["Turno diurno"],
                        "notas": f"Horario oficial publicado: {horario}"
                    })
        except Exception as e:
            print(f"Aviso durante scraping: {e}")
        finally:
            browser.close()

    # Protección: solo sobrescribir guardias.json si se extrajeron datos válidos
    if farmacias_extraidas:
        salida = {
            "actualizado": datetime.now().astimezone().isoformat(),
            "fuente": "Colegio Oficial de Farmacéuticos",
            "farmacias": farmacias_extraidas
        }
        os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
        with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
            json.dump(salida, f, ensure_ascii=False, indent=2)
        print(f"OK: {len(farmacias_extraidas)} farmacias actualizadas.")
    else:
        print("Sin cambios nuevos: se conservan los datos anteriores en guardias.json.")

    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    ejecutar_scraping()
