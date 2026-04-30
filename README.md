# 🗺 GeoTrack – Interaktiver Leaflet Kartenserver

## Schnellstart

```bash
python server.py
```
Der Browser öffnet sich automatisch auf http://localhost:8080

---

## Features

### Karten-Features
- **Dunkles Kartenthema** (CartoDB Dark Matter)
- **Satellitenbild-Toggle** (Esri World Imagery)
- **4 vordefinierte Zonen** rund um Limburg an der Lahn
- **8 POI-Marker** (Dom, Bahnhof, Krankenhaus, etc.)
- **4 Live-Fahrzeuge** mit animierten Bewegungspfaden und Trails

### Interaktive Modi (Buttons oben rechts)
| Button | Funktion |
|--------|----------|
| 📍 Marker | Klicke auf die Karte → Marker mit Nummer platzieren |
| 🔵 Wegpunkt | Wegpunkte setzen, Route wird automatisch gezeichnet |
| ⬡ Fläche | Ecken klicken, Doppelklick → Fläche abschließen |
| ✕ Alles löschen | Entfernt alle benutzerdefinierten Elemente |

### Sidebar
- **Wegpunkte**: Liste + "Route berechnen"-Button
- **Live-Fahrzeuge**: Echtzeit-Koordinaten, "+ Fahrzeug hinzufügen"
- **Layer**: Satelliten, Heatmap, Routen, Zonen ein-/ausblenden
- **Ereignisprotokoll**: Alle Aktionen werden geloggt

### Zonen (vordefiniert)
- 🌿 Naturschutzgebiet (grün)
- ⛔ Sperrzone Industriegebiet (rot)
- 🏗 Baugebiet Nord (gelb)
- 📡 Kontrollzone Stadtmitte (lila)

---

## Anforderungen
- Python 3.6+ (standardmäßig vorinstalliert)
- Internetverbindung für Kartenkacheln & Leaflet CDN
