import { MAP_DEFAULTS } from '../constants.js';

/* Leaflet map setup. Expects Leaflet (global `L`) to be loaded as a classic script */
export class MapService {
    constructor({ api, defaults = MAP_DEFAULTS } = {}) {
        this.api = api;
        this.defaults = defaults;
    }

    /*
    Create a Leaflet map in the div with the given ID.
    The map is stored on mapObject.map (kept for compatibility with the old API) and
    mapObject is returned once the backcountry unit layer (if requested) has loaded
    */
    async configureMap(divID, { mapObject = {}, showBackcountryUnits = true } = {}) {
        const map = L.map(divID, {
            editable: true,
            scrollWheelZoom: false,
            center: this.defaults.center,
            zoom: this.defaults.zoom
        });

        // Base layers the user can switch between (topo is the default)
        const baseMaps = {
            'USGS Topos': L.tileLayer(
                'https://services.arcgisonline.com/ArcGIS/rest/services/USA_Topo_Maps/MapServer/tile/{z}/{y}/{x}',
                {
                    attribution: `Tiles &copy; Esri &mdash; Source: <a href="http://goto.arcgisonline.com/maps/USA_Topo_Maps" target="_blank">Esri</a>, ${new Date().getFullYear()}`
                }
            ).addTo(map),
            'Satellite': L.tileLayer(
                'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
                {
                    attribution: 'Tiles &copy; Esri &mdash; Source: Esri, i-cubed, USDA, USGS, AEX, GeoEye, Getmapping, Aerogrid, IGN, IGP, UPR-EGP, and the GIS User Community'
                }
            )
        };
        const layerControl = L.control.layers(baseMaps).addTo(map);

        // Don't let the user zoom past the topo layer's max zoom
        mapObject.map = map.setMaxZoom(this.defaults.maxZoom);
        mapObject.layerControl = layerControl;

        if (showBackcountryUnits) {
            try {
                const geojson = await $.get({ url: 'assets/backcountry_units.json' });
                this._addBackcountryUnits(map, layerControl, geojson);
            } catch (err) {
                // The map is still usable without the unit overlay, so log and carry on
                console.log('BC unit geojson read failed: ' + err);
            }
        }

        return mapObject;
    }

    /* Add the backcountry unit polygons as a toggleable overlay with hover effects */
    _addBackcountryUnits(map, layerControl, geojson) {
        const defaultStyle = { color: '#000', opacity: 0.2, fillColor: '#000', fillOpacity: 0.15 };
        const hoverStyle = { color: '#000', opacity: 0.4, fillColor: '#000', fillOpacity: 0.05 };
        const tooltipHandler = layer => layer.feature.properties.Unit + ': ' + layer.feature.properties.Name;

        const geoJSONLayer = L.geoJSON(geojson, {
            style: defaultStyle,
            // Highlight a unit on hover
            onEachFeature: (feature, layer) => {
                layer.on({
                    mouseover: e => {
                        e.target.setStyle(hoverStyle);
                        if (!L.Browser.ie && !L.Browser.opera && !L.Browser.edge) e.target.bringToFront();
                    },
                    mouseout: e => geoJSONLayer.resetStyle(e.target)
                });
            }
        }).bindTooltip(tooltipHandler, { sticky: true }).addTo(map);

        layerControl.addOverlay(geoJSONLayer, 'Backcountry Units');
        return geoJSONLayer;
    }

    /* Pan/zoom to fit all marker layers, but only if some are outside the current view */
    fitMapBoundsToLocations(mapObject) {
        const mapBounds = mapObject.map.getBounds();
        const outsideCurrentView = mapObject.layers.filter(layer => !mapBounds.contains(layer.getLatLng()));

        if (outsideCurrentView.length) {
            mapObject.map.fitBounds(
                (new L.featureGroup(mapObject.layers)).getBounds(),
                { maxZoom: this.defaults.maxInitialZoom || 15 }
            );
        }
    }
}