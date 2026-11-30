#!/usr/bin/env python3
"""
PyGan AgroSat - Servidor Web Flask para Monitoreo Satelital de Precisión.
Fase 3: Servicio de Dashboard interactivo, API de datos y Radar de Pasadas Satelitales Sectorizado.
Incluye políticas anti-caché y cálculo de nubes locales en vivo para el Radar.
"""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from flask import Flask, jsonify, render_template, abort, make_response, request
import geopandas as gpd
from shapely.ops import unary_union
import numpy as np
import rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.windows import from_bounds
from rasterio.features import geometry_mask
import pystac_client
import planetary_computer

app = Flask(__name__)

# Configuración estricta anti-caché y auto-recarga
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "datos_procesados.json"
SHP_PATH = BASE_DIR / "satelital" / "pygan.shp"
if not SHP_PATH.exists():
    SHP_PATH = BASE_DIR / "satelital" / "Pygan.shp"

# Cache en memoria para nubes locales del radar (evita re-descargar SCL en cada click)
RADAR_CACHE_FILE = BASE_DIR / "modelos" / "radar_nubes_cache.json"

@app.after_request
def add_no_cache_headers(response):
    """Evita que el navegador web guarde copias viejas en caché."""
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

@app.route("/")
def index():
    """Ruta principal: Renderiza el Dashboard web interactivo."""
    return render_template("index.html")

@app.route("/api/datos")
def api_datos():
    """
    Endpoint REST: Retorna el dataset procesado de polígonos,
    geometrías GeoJSON, metadatos, nubes y series temporales.
    """
    if not DATA_FILE.exists():
        abort(404, description="No se encontró datos_procesados.json. Ejecute actualizar_semanal.py primero.")
    
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    return jsonify(data)

def calcular_nube_local_scl(scl_href, crop_bounds_utm, farm_geom, target_crs="EPSG:32717"):
    """Descarga por ventana la banda SCL y calcula el porcentaje exacto sobre la finca."""
    cloud_classes = {3, 8, 9, 10}
    try:
        with rasterio.open(scl_href) as src:
            with WarpedVRT(src, crs=target_crs, resampling=Resampling.nearest) as vrt:
                win = from_bounds(*crop_bounds_utm, transform=vrt.transform).round_offsets().round_lengths()
                scl_data = vrt.read(1, window=win)
                win_transform = vrt.window_transform(win)

        out_mask = geometry_mask([farm_geom], out_shape=scl_data.shape, transform=win_transform, invert=False)
        farm_px = scl_data[~out_mask]
        if len(farm_px) == 0:
            return 100.0
        clouds_found = np.isin(farm_px, list(cloud_classes)).sum()
        return round(float((clouds_found / len(farm_px)) * 100.0), 1)
    except Exception:
        return None

@app.route("/api/satelite/pasadas-recientes")
def pasadas_recientes():
    """
    Endpoint en vivo del Radar:
    Sectoriza la nubosidad en la REGION vs nubosidad real en la FINCA (SCL)
    y genera recomendación técnica de si conviene o no correr el backend.
    """
    try:
        # Cargar fechas ya procesadas en el sistema
        fechas_procesadas = set()
        mapa_nubes_existentes = {}
        if DATA_FILE.exists():
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                d_proc = json.load(f)
                fechas_procesadas = set(d_proc.get("metadata", {}).get("fechas", []))
                for fi in d_proc.get("fechas_info", []):
                    mapa_nubes_existentes[fi["fecha"]] = fi.get("cloud_cover_finca", None)

        # Cargar cache de radar si existe
        cache_radar = {}
        if RADAR_CACHE_FILE.exists():
            try:
                with open(RADAR_CACHE_FILE, "r", encoding="utf-8") as f:
                    cache_radar = json.load(f)
            except Exception:
                cache_radar = {}

        # Preparar geometría para corte de SCL
        gdf = gpd.read_file(SHP_PATH)
        if gdf.crs is None or gdf.crs.to_string() != "EPSG:32717":
            gdf = gdf.to_crs("EPSG:32717")
        farm_geom = gdf.union_all() if hasattr(gdf, "union_all") else unary_union(gdf.geometry)
        minx, miny, maxx, maxy = gdf.total_bounds
        crop_bounds_utm = (minx - 100, miny - 100, maxx + 100, maxy + 100)

        gdf_wgs84 = gdf.to_crs(epsg=4326)
        bbox = list(gdf_wgs84.total_bounds)

        stac_url = "https://planetarycomputer.microsoft.com/api/stac/v1"
        catalog = pystac_client.Client.open(stac_url, modifier=planetary_computer.sign_inplace)

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)
        date_range = f"{start_date.strftime('%Y-%m-%d')}/{end_date.strftime('%Y-%m-%d')}"

        search = catalog.search(
            collections=["sentinel-2-l2a"],
            bbox=bbox,
            datetime=date_range,
            sortby=[{"field": "datetime", "direction": "desc"}],
            max_items=18
        )

        items = list(search.items())
        pasadas = []
        cache_modificado = False

        for it in items:
            dt_str = it.datetime.strftime("%Y-%m-%d")
            cloud_reg = round(float(it.properties.get("eo:cloud_cover", 0.0)), 1)
            sat = it.properties.get("platform", "Sentinel-2")

            # Obtener nube local (1. de datos_procesados, 2. de cache, 3. cálculo al vuelo con SCL)
            cloud_finca = mapa_nubes_existentes.get(dt_str)
            if cloud_finca is None and dt_str in cache_radar:
                cloud_finca = cache_radar[dt_str]

            if cloud_finca is None and "SCL" in it.assets:
                # Calcular nube local en vivo con SCL
                cloud_finca = calcular_nube_local_scl(it.assets["SCL"].href, crop_bounds_utm, farm_geom)
                if cloud_finca is not None:
                    cache_radar[dt_str] = cloud_finca
                    cache_modificado = True

            if cloud_finca is None:
                cloud_finca = cloud_reg  # Fallback

            # Recomendación inteligente para el operador
            if cloud_finca <= 15.0:
                recomendacion = "🟢 APTA / DESCARGAR"
                color_rec = "success"
                icono = "fa-check"
            elif cloud_finca <= 35.0:
                recomendacion = "🟡 PARCIAL / PRECAUCIÓN"
                color_rec = "warning"
                icono = "fa-triangle-exclamation"
            else:
                recomendacion = "🔴 DESCARTAR (Mucha Nube)"
                color_rec = "danger"
                icono = "fa-circle-xmark"

            pasadas.append({
                "fecha": dt_str,
                "hora": it.datetime.strftime("%H:%M UTC"),
                "satelite": sat,
                "nubes_finca": cloud_finca,
                "nubes_region": cloud_reg,
                "recomendacion": recomendacion,
                "color_rec": color_rec,
                "icono_rec": icono,
                "ya_procesada": dt_str in fechas_procesadas,
                "scene_id": it.id
            })

        if cache_modificado:
            RADAR_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(RADAR_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(cache_radar, f)

        return jsonify({
            "status": "success",
            "total_pasadas": len(pasadas),
            "rango_fechas": date_range,
            "pasadas": pasadas
        })

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/satelite/procesar-fecha", methods=["POST"])
def procesar_fecha_api():
    """
    Endpoint para procesar una fecha satelital seleccionada desde el frontend en 1 clic.
    Descarga bandas desde Microsoft Planetary Computer y ejecuta la inferencia de Random Forest.
    """
    try:
        payload = request.get_json(silent=True) or {}
        fecha = payload.get("fecha")
        if not fecha:
            return jsonify({"status": "error", "message": "Parámetro 'fecha' requerido (formato YYYY-MM-DD)"}), 400

        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            return jsonify({"status": "error", "message": "Formato de fecha inválido. Debe ser YYYY-MM-DD"}), 400

        from descargar_satelite import procesar_fecha_satelital
        from evaluar_cobertura_rf import evaluar_cobertura

        # 1. Descarga satelital y estadísticas zonales
        ok = procesar_fecha_satelital(fecha, json_path=DATA_FILE)
        if not ok:
            return jsonify({
                "status": "error", 
                "message": f"No se encontró una pasada válida de Sentinel-2 para la fecha {fecha} en Microsoft Planetary Computer."
            }), 404

        # 2. Inferencia de Random Forest (Cobertura foliar vs Suelo)
        rf_msg = "Inferencia Random Forest completada exitosamente."
        try:
            evaluar_cobertura(fecha)
        except Exception as e_rf:
            rf_msg = f"Aviso Random Forest: {e_rf}"

        return jsonify({
            "status": "success",
            "message": f"¡Pasada satelital del {fecha} procesada e integrada exitosamente!",
            "fecha": fecha,
            "rf_info": rf_msg
        })

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/health")
def health():
    """Endpoint de comprobación de salud para despliegue en VPS / Kubernetes / Docker."""
    return jsonify({
        "status": "healthy",
        "data_ready": DATA_FILE.exists(),
        "service": "PyGan AgroSat Flask Engine"
    })

if __name__ == "__main__":
    puerto = int(os.environ.get("PORT", 5055))
    print("=" * 65)
    print("🚀 INICIANDO SERVIDOR FLASK - PYGAN AGROSAT (PRODUCCIÓN / DEV)")
    print(f"   -> Puerto Configurado: {puerto}")
    print(f"   -> Acceso Local: http://127.0.0.1:{puerto}")
    print(f"   -> Acceso en Red / VPS: http://0.0.0.0:{puerto}")
    print("=" * 65)
    app.run(host="0.0.0.0", port=puerto, debug=False)
