import json
import os
import re
from datetime import datetime
from urllib.parse import parse_qs, urlencode, urlparse

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

OUTPUT_PATH = "public/data/guardias.json"
DEBUG_HTML_PATH = "scraper/debug_last_run.html"
MICOF_URL = "https://www.micof.es/ver/124/"
MUNICIPIOS_OBJETIVO = ["Chiva", "Cheste", "Buñol", "Godelleta", "Aldaia"]
HORARIO_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–—]\s*(\d{1,2}:\d{2})")


def limpiar_telefono(raw_tel):
    digitos = re.sub(r"\D", "", raw_tel or "")
    return digitos[-9:] if len(digitos) >= 9 else digitos


def separar_direccion_municipio(direccion_raw, municipio_buscado):
    match = re.search(r"[.,]\s*([^.,]+)$", direccion_raw.strip())
    if match:
        direccion = direccion_raw[:match.start()].strip(" .,")
        municipio = match.group(1).strip()
        if direccion and re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’ -]*", municipio):
            return direccion, municipio
    return direccion_raw.strip(), municipio_buscado


def parsear_horario(horario):
    tramos = HORARIO_RE.findall(horario or "")
    if not tramos:
        return None

    es_24h = bool(re.search(r"\b24\s*(?:h|horas)\b", horario, re.IGNORECASE)) or any(
        inicio == fin for inicio, fin in tramos
    )
    return {
        "apertura": tramos[0][0],
        "cierre": tramos[-1][1],
        "tramos": [f"{inicio}-{fin}" for inicio, fin in tramos],
        "es24h": es_24h,
        "timbreNocturno": es_24h,
        "servicios": ["Guardia 24h", "Timbre nocturno"] if es_24h else ["Farmacia de guardia"],
        "notas": f"Horario MICOF: {horario}",
    }


def extraer_coordenadas(href):
    query = parse_qs(urlparse(href or "").query)
    valores = query.get("q", [])
    if not valores:
        return None

    match = re.fullmatch(
        r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*",
        valores[0],
    )
    if not match:
        return None

    lat, lng = map(float, match.groups())
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return lat, lng


def extraer_items_municipio(html, municipio_buscado, ids_vistos, es_guardia_real=False):
    soup = BeautifulSoup(html, "html.parser")
    items = soup.select(".farmacia-resultados--listado .farmacia-resultados__item")
    resultados = []

    for idx, item in enumerate(items, start=1):
        estilo = (item.get("style") or "").replace(" ", "").lower()
        if item.has_attr("hidden") or "display:none" in estilo:
            continue

        direccion_el = item.select_one(".farmacia-resultados__direccion")
        if not direccion_el:
            continue
        direccion_raw = direccion_el.get_text(" ", strip=True)
        direccion, municipio = separar_direccion_municipio(
            direccion_raw, municipio_buscado
        )

        telefono = ""
        horarios = []
        for elemento in item.select(".farmacia-detalle__horario"):
            texto = elemento.get_text(" ", strip=True)
            if texto.lower().startswith("tel"):
                telefono = limpiar_telefono(texto)
            elif texto:
                horarios.append(texto)
        horario = ", ".join(horarios)
        info_horario = parsear_horario(horario)
        if not info_horario:
            print(f"{municipio}: se omite farmacia sin horario reconocible ({direccion}).")
            continue

        mapa_el = item.select_one(
            ".farmacia-detalle__link a[href*='maps.google.com'][href*='q='], "
            ".farmacia-detalle__link a[href*='google.com/maps'][href*='q=']"
        )
        coordenadas = extraer_coordenadas(mapa_el.get("href") if mapa_el else "")
        if not coordenadas:
            print(f"{municipio}: se omite farmacia sin coordenadas válidas ({direccion}).")
            continue
        lat, lng = coordenadas

        ficha_el = item.select_one(".farmacia-detalle__link a[href*='/farmacia/ver/']")
        href_ficha = ficha_el.get("href", "") if ficha_el else ""
        id_match = re.search(r"/farmacia/ver/(\d+)", href_ficha)
        micof_id = id_match.group(1) if id_match else None
        unique_id = micof_id or f"{municipio.lower()}-{limpiar_telefono(telefono) or idx}"
        if unique_id in ids_vistos:
            farmacia_existente = ids_vistos[unique_id]
            if municipio_buscado not in farmacia_existente["municipiosBusqueda"]:
                farmacia_existente["municipiosBusqueda"].append(municipio_buscado)
            if es_guardia_real:
                farmacia_existente.update({
                    "apertura": info_horario["apertura"],
                    "cierre": info_horario["cierre"],
                    "tramos": info_horario["tramos"],
                    "esGuardiaReal": True,
                    "es24h": True,
                })
            continue

        farmacia = {
            "id": f"micof-{unique_id}",
            "nombre": f"Farmacia MICOF {micof_id}" if micof_id else f"Farmacia de guardia en {municipio}",
            "direccion": direccion,
            "municipio": municipio,
            "municipiosBusqueda": [municipio_buscado],
            "telefono": telefono,
            "lat": lat,
            "lng": lng,
            **info_horario,
            "esGuardiaReal": es_guardia_real,
            "es24h": info_horario["es24h"] or es_guardia_real,
        }
        ids_vistos[unique_id] = farmacia
        resultados.append(farmacia)

    return resultados, len(items)


def ejecutar_scraping():
    farmacias_extraidas = []
    ids_vistos = {}
    ultimo_html = ""
    fecha_guardia = datetime.now().astimezone().strftime("%d/%m/%Y 23:30")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        endpoints_detectados = set()

        def on_response(response):
            content_type = response.headers.get("content-type", "").lower()
            keywords = ("guardia", "farmacia", "turno", "oficina")
            if "application/json" in content_type and any(
                keyword in response.url.lower() for keyword in keywords
            ):
                endpoints_detectados.add(response.url.split("?", 1)[0].split("#", 1)[0])

        page.on("response", on_response)

        try:
            for municipio in MUNICIPIOS_OBJETIVO:
                for es_guardia_real in (False, True):
                    parametros = {
                        "buscarLocalidadCp": municipio,
                        "buscarGuardia": "on",
                    }
                    if es_guardia_real:
                        parametros["buscarFecha"] = fecha_guardia
                    url = f"{MICOF_URL}?{urlencode(parametros)}"
                    tipo_consulta = "turno 23:30" if es_guardia_real else "horario actual"
                    print(f"Consultando MICOF para {municipio} ({tipo_consulta}): {url}")
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(500)
                        ultimo_html = page.content()
                        print(f"Página recibida: {page.url} | Título: {page.title()}")

                        if "anti-ddos" in page.title().lower() or "firewall" in page.title().lower():
                            print(f"{municipio}: MICOF muestra una página de protección; no se intentará sortearla.")
                            continue

                        nuevas, total_items = extraer_items_municipio(
                            ultimo_html, municipio, ids_vistos, es_guardia_real
                        )
                        print(f"{municipio} ({tipo_consulta}): tarjetas={total_items}, farmacias válidas={len(nuevas)}.")
                        farmacias_extraidas.extend(nuevas)
                        page.wait_for_timeout(1000)
                    except Exception as exc:
                        print(f"Error consultando MICOF para {municipio} ({tipo_consulta}): {exc}")
        finally:
            browser.close()

    if endpoints_detectados:
        print("Endpoints JSON detectados:", sorted(endpoints_detectados))
    else:
        print("No se detectaron endpoints JSON relacionados con guardias.")

    if farmacias_extraidas:
        salida = {
            "actualizado": datetime.now().astimezone().isoformat(),
            "fuente": "MICOF Valencia",
            "farmacias": farmacias_extraidas,
        }
        os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
        with open(OUTPUT_PATH, "w", encoding="utf-8") as archivo:
            json.dump(salida, archivo, ensure_ascii=False, indent=2)
        print(f"OK: {len(farmacias_extraidas)} farmacias MICOF guardadas en {OUTPUT_PATH}.")
    else:
        os.makedirs(os.path.dirname(DEBUG_HTML_PATH), exist_ok=True)
        with open(DEBUG_HTML_PATH, "w", encoding="utf-8") as archivo:
            archivo.write(ultimo_html)
        print(f"Sin resultados válidos; se conservan los datos actuales. HTML guardado en {DEBUG_HTML_PATH}.")


if __name__ == "__main__":
    ejecutar_scraping()
