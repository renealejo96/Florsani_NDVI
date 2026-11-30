import urllib.request
import json

with urllib.request.urlopen("http://127.0.0.1:5055/api/datos") as resp:
    d = json.load(resp)
    fechas = d["metadata"]["fechas"]
    print(f"Total fechas en API: {len(fechas)}")
    print(f"Última fecha (ayer): {fechas[-1]}")
    info_ayer = next(fi for fi in d["fechas_info"] if fi["fecha"] == "2026-11-16")
    print("Detalle de ayer:", info_ayer)
    primer_bloque = d["poligonos"][0]
    print(f"Bloque {primer_bloque['bloque_nombre']} ({primer_bloque.get('cultivo')} - {primer_bloque.get('variedad')}):")
    print("   Indicadores de ayer:", primer_bloque["historial"].get("2026-11-16"))
