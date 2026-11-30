import json

with open('datos_procesados.json', 'r', encoding='utf-8') as f:
    d = json.load(f)

fechas = d['metadata']['fechas']
print('Total fechas registradas:', len(fechas))
print('Ultimas 3 fechas:', fechas[-3:])

info_28 = next((fi for fi in d.get('fechas_info', []) if fi['fecha'] == '2026-11-28'), None)
print('Info fecha 2026-11-28:', info_28)

valid_ndvi = [p['historial']['2026-11-28']['ndvi_med'] for p in d['poligonos'] if '2026-11-28' in p.get('historial', {}) and p['historial']['2026-11-28'].get('ndvi_med', 0) > 0]
print(f'Bloques con datos validos de NDVI el 28-Nov: {len(valid_ndvi)} de {len(d["poligonos"])}')
if valid_ndvi:
    import numpy as np
    print(f'NDVI Promedio Finca (28-Nov): {np.mean(valid_ndvi):.3f} (Min: {np.min(valid_ndvi):.3f}, Max: {np.max(valid_ndvi):.3f})')
