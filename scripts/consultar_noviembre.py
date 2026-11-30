#!/usr/bin/env python3
import pystac_client
import planetary_computer

bbox = [-78.405976, 0.139019, -78.385796, 0.146912]
catalog = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=planetary_computer.sign_inplace)
search = catalog.search(
    collections=["sentinel-2-l2a"],
    bbox=bbox,
    datetime="2026-11-01/2026-11-17",
    sortby=[{"field": "datetime", "direction": "desc"}]
)
items = list(search.items())
print(f"Total encontradas en noviembre: {len(items)}")
for it in items:
    dt = it.datetime.strftime("%Y-%m-%d %H:%M")
    clouds = it.properties.get("eo:cloud_cover", 0)
    sat = it.properties.get("platform", "S2")
    print(f"Fecha: {dt} | Nubes: {clouds:.1f}% | Satélite: {sat} | ID: {it.id}")
