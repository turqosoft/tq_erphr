function make_distance_label_html(label, color) {
    const badge_color = color || "#2563eb";
    return `<div style="background: rgba(255, 255, 255, 0.96); border: 1.5px solid ${badge_color}; border-radius: 12px; color: #111827; font-size: 11px; font-weight: 700; line-height: 1.1; padding: 3px 8px; box-shadow: 0 2px 6px rgba(0, 0, 0, 0.22); white-space: nowrap; display: inline-flex; align-items: center; gap: 5px;"><span style="width: 7px; height: 7px; border-radius: 50%; background: ${badge_color}; display: inline-block;"></span><span>${frappe.utils.escape_html(label || "")}</span></div>`;
}

function make_route_marker_html(label, color, shape) {
    const is_diamond = shape === "diamond";
    const wrapper_style = [
        "width: 28px",
        "height: 28px",
        "display: flex",
        "align-items: center",
        "justify-content: center",
        `background: ${color}`,
        "border: 2px solid #ffffff",
        "box-shadow: 0 2px 6px rgba(0, 0, 0, 0.35)",
        "color: #ffffff",
        "font-size: 12px",
        "font-weight: 700",
        "line-height: 1",
        is_diamond ? "border-radius: 4px" : "border-radius: 50%",
        is_diamond ? "transform: rotate(45deg)" : ""
    ].filter(Boolean).join("; ");

    const label_style = is_diamond ? "transform: rotate(-45deg)" : "";

    return `<div style="${wrapper_style}"><span style="${label_style}">${frappe.utils.escape_html(label || "")}</span></div>`;
}

function apply_route_map_styles(frm) {
    const route_field = frm.fields_dict.employee_route;

    if (!route_field) {
        return;
    }

    const marker_offsets = {};
    const offset_step = 0.00005;

    function make_distance_label_icon(label, color) {
        return L.divIcon({
            className: "eem-route-distance-label",
            html: make_distance_label_html(label, color),
            iconSize: null,
            iconAnchor: [18, 8]
        });
    }

    function make_route_icon(label, color, shape) {
        return L.divIcon({
            className: "eem-route-marker",
            html: make_route_marker_html(label, color, shape),
            iconSize: [28, 28],
            iconAnchor: [14, 14]
        });
    }

    route_field.point_to_layer = function(feature, latlng) {
        const properties = feature.properties || {};
        const name = properties.name || "";
        const coord_key = [
            Number(latlng.lat).toFixed(6),
            Number(latlng.lng).toFixed(6)
        ].join(",");
        const offset_count = marker_offsets[coord_key] || 0;

        marker_offsets[coord_key] = offset_count + 1;

        if (offset_count) {
            latlng = L.latLng(
                latlng.lat + offset_step * offset_count,
                latlng.lng + offset_step * offset_count
            );
        }

        if (name === "Distance Label") {
            return L.marker(latlng, {
                icon: make_distance_label_icon(properties.distance_label || "", properties.color)
            });
        }

        if (name === "Start Location") {
            return L.marker(latlng, {
                icon: make_route_icon("S", "#00a83b", "circle")
            });
        }

        if (name.startsWith("Site ")) {
            const site_index = (name.match(/^Site (\d+)/) || [])[1] || "";

            return L.marker(latlng, {
                icon: make_route_icon(site_index, "#0066ff", "circle")
            });
        }

        if (name === "End Location") {
            return L.marker(latlng, {
                icon: make_route_icon("E", "#d93025", "diamond")
            });
        }

        return L.marker(latlng);
    };

    route_field.set_style = function(feature) {
        const properties = feature.properties || {};

        if (properties.name === "Direction") {
            return {
                color: properties.stroke || "#333333",
                weight: properties["stroke-width"] || 2,
                fillColor: properties.fill || "#333333",
                fillOpacity: properties["fill-opacity"] || 1
            };
        }

        if (properties.name === "Travel Route") {
            return {
                color: properties.stroke || "#333333",
                weight: properties["stroke-width"] || 3,
                opacity: 0.9
            };
        }

        return {};
    };

    route_field.on_each_feature = function(feature, layer) {
        if (!feature.properties) {
            return;
        }

        if (feature.properties.name === "Distance Label") {
            return;
        }

        if (feature.properties.name) {
            layer.bindTooltip(feature.properties.name);
        }
    };

    if (route_field.map && frm.doc.employee_route) {
        route_field.bind_leaflet_data(frm.doc.employee_route);
    }
}

function load_google_maps_api(api_key) {
    if (window.google && window.google.maps) {
        return Promise.resolve();
    }

    if (window.__eem_gmaps_promise && window.__eem_gmaps_key === api_key) {
        return window.__eem_gmaps_promise;
    }

    window.__eem_gmaps_key = api_key;
    window.__eem_gmaps_promise = new Promise((resolve, reject) => {
        window.__eemInitGoogleMaps = function() {
            resolve();
        };

        const script = document.createElement("script");
        script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(api_key)}&callback=__eemInitGoogleMaps`;
        script.async = true;
        script.defer = true;
        script.onerror = () => {
            window.__eem_gmaps_promise = null;
            reject(new Error("Failed to load Google Maps API script."));
        };
        document.head.appendChild(script);
    });

    return window.__eem_gmaps_promise;
}

function create_google_html_overlay(position, html, map, options = {}) {
    class HtmlOverlay extends google.maps.OverlayView {
        constructor(pos, content, opts) {
            super();
            this.position = pos;
            this.content = content;
            this.options = opts;
            this.div = null;
        }

        onAdd() {
            const div = document.createElement("div");
            div.style.position = "absolute";
            div.style.transform = "translate(-50%, -50%)";
            div.style.zIndex = String(this.options.zIndex || 20);
            div.innerHTML = this.content;

            if (this.options.title) {
                div.title = this.options.title;
            }
            if (this.options.onClick) {
                div.style.cursor = "pointer";
                div.addEventListener("click", (e) => {
                    e.stopPropagation();
                    this.options.onClick(this.position);
                });
            } else {
                div.style.pointerEvents = "none";
            }

            this.div = div;
            const panes = this.getPanes();
            const target_pane = this.options.pane && panes[this.options.pane]
                ? panes[this.options.pane]
                : (this.options.clickable ? panes.overlayMouseTarget : panes.floatPane);
            target_pane.appendChild(div);
        }

        draw() {
            if (!this.div) {
                return;
            }
            const projection = this.getProjection();
            if (!projection) {
                return;
            }
            const point = projection.fromLatLngToDivPixel(this.position);
            if (point) {
                this.div.style.left = `${point.x}px`;
                this.div.style.top = `${point.y}px`;
            }
        }

        onRemove() {
            if (this.div && this.div.parentNode) {
                this.div.parentNode.removeChild(this.div);
                this.div = null;
            }
        }
    }

    const overlay = new HtmlOverlay(position, html, options);
    overlay.setMap(map);
    return overlay;
}

function render_google_route_map(frm, api_key) {
    const html_field = frm.fields_dict.employee_route_map_html;
    if (!html_field || !html_field.$wrapper) {
        return;
    }

    const wrapper = html_field.$wrapper;
    wrapper.empty();

    if (!api_key) {
        wrapper.html(
            `<div class="alert alert-warning" style="margin: 8px 0;">
                ${__("Google Map Key is not configured in TQ ERPHRHR Settings.")}
            </div>`
        );
        return;
    }

    const map_el = $('<div class="eem-google-route-map"></div>')
        .css({
            height: "450px",
            width: "100%",
            borderRadius: "8px",
            border: "1px solid var(--border-color, #d1d8dd)"
        })
        .appendTo(wrapper)[0];

    let geojson = null;
    if (frm.doc.employee_route) {
        try {
            geojson = typeof frm.doc.employee_route === "string"
                ? JSON.parse(frm.doc.employee_route)
                : frm.doc.employee_route;
        } catch (err) {
            console.error("Invalid employee_route GeoJSON:", err);
        }
    }

    load_google_maps_api(api_key)
        .then(() => {
            const map = new google.maps.Map(map_el, {
                center: { lat: 20.5937, lng: 78.9629 },
                zoom: 5,
                mapTypeControl: true,
                streetViewControl: false,
                fullscreenControl: true
            });

            const features = (geojson && Array.isArray(geojson.features)) ? geojson.features : [];
            if (!features.length) {
                return;
            }

            const bounds = new google.maps.LatLngBounds();
            const info_window = new google.maps.InfoWindow();
            const marker_offsets = {};
            const offset_step = 0.00005;
            let point_count = 0;
            let last_latlng = null;

            function open_info(pos, title) {
                info_window.setContent(`<div style="font-weight: 600; font-size: 12px;">${frappe.utils.escape_html(title)}</div>`);
                info_window.setPosition(pos);
                info_window.open(map);
            }

            features.forEach((feature) => {
                const geometry = feature.geometry || {};
                const properties = feature.properties || {};
                const name = properties.name || "";

                if (geometry.type === "LineString" && Array.isArray(geometry.coordinates)) {
                    const leg_color = properties.stroke || "#2563eb";
                    const stroke_weight = properties["stroke-width"] || 4.5;
                    const path = geometry.coordinates.map(([lng, lat]) => {
                        const pos = new google.maps.LatLng(lat, lng);
                        bounds.extend(pos);
                        return pos;
                    });

                    // White outer casing so each colored leg stands out on the map
                    new google.maps.Polyline({
                        path,
                        strokeColor: "#ffffff",
                        strokeWeight: stroke_weight + 3,
                        strokeOpacity: 0.9,
                        zIndex: 1,
                        map
                    });

                    const route_line = new google.maps.Polyline({
                        path,
                        strokeColor: leg_color,
                        strokeWeight: stroke_weight,
                        strokeOpacity: 0.95,
                        zIndex: 2,
                        icons: [
                            {
                                icon: {
                                    path: google.maps.SymbolPath.FORWARD_CLOSED_ARROW,
                                    scale: 3.2,
                                    fillColor: "#ffffff",
                                    fillOpacity: 1,
                                    strokeColor: leg_color,
                                    strokeWeight: 1.5
                                },
                                offset: "50px",
                                repeat: "100px"
                            }
                        ],
                        map
                    });

                    if (properties.leg_index || properties.distance) {
                        route_line.addListener("click", (e) => {
                            const leg_title = properties.leg_index ? `Leg ${properties.leg_index}` : "Travel Route";
                            const dist_text = properties.distance ? ` — ${Number(properties.distance).toFixed(3)} km` : "";
                            open_info(e.latLng, `${leg_title}${dist_text}`);
                        });
                    }
                } else if (geometry.type === "Polygon" && name !== "Direction" && Array.isArray(geometry.coordinates) && geometry.coordinates[0]) {
                    const ring = geometry.coordinates[0].map(([lng, lat]) => new google.maps.LatLng(lat, lng));
                    new google.maps.Polygon({
                        paths: ring,
                        strokeColor: properties.stroke || "#0f766e",
                        strokeWeight: properties["stroke-width"] || 2,
                        fillColor: properties.fill || "#0f766e",
                        fillOpacity: properties["fill-opacity"] !== undefined ? properties["fill-opacity"] : 1,
                        map
                    });
                } else if (geometry.type === "Point" && Array.isArray(geometry.coordinates)) {
                    const raw_lng = Number(geometry.coordinates[0]);
                    const raw_lat = Number(geometry.coordinates[1]);
                    const coord_key = `${raw_lat.toFixed(6)},${raw_lng.toFixed(6)}`;
                    const offset_count = marker_offsets[coord_key] || 0;
                    marker_offsets[coord_key] = offset_count + 1;

                    const lat = raw_lat + offset_step * offset_count;
                    const lng = raw_lng + offset_step * offset_count;
                    const pos = new google.maps.LatLng(lat, lng);

                    bounds.extend(pos);
                    point_count += 1;
                    last_latlng = pos;

                    if (name === "Distance Label") {
                        create_google_html_overlay(
                            pos,
                            make_distance_label_html(properties.distance_label || "", properties.color),
                            map,
                            { pane: "floatPane", zIndex: 100, clickable: false }
                        );
                    } else if (name === "Start Location") {
                        create_google_html_overlay(
                            pos,
                            make_route_marker_html("S", "#00a83b", "circle"),
                            map,
                            {
                                title: name,
                                zIndex: 30,
                                clickable: true,
                                onClick: (p) => open_info(p, name)
                            }
                        );
                    } else if (name.startsWith("Site ")) {
                        const site_index = (name.match(/^Site (\d+)/) || [])[1] || "";
                        create_google_html_overlay(
                            pos,
                            make_route_marker_html(site_index, "#0066ff", "circle"),
                            map,
                            {
                                title: name,
                                zIndex: 25,
                                clickable: true,
                                onClick: (p) => open_info(p, name)
                            }
                        );
                    } else if (name === "End Location") {
                        create_google_html_overlay(
                            pos,
                            make_route_marker_html("E", "#d93025", "diamond"),
                            map,
                            {
                                title: name,
                                zIndex: 30,
                                clickable: true,
                                onClick: (p) => open_info(p, name)
                            }
                        );
                    } else {
                        const marker = new google.maps.Marker({
                            position: pos,
                            map,
                            title: name
                        });
                        if (name) {
                            marker.addListener("click", () => open_info(pos, name));
                        }
                    }
                }
            });

            if (point_count > 1) {
                map.fitBounds(bounds, 40);
            } else if (point_count === 1 && last_latlng) {
                map.setCenter(last_latlng);
                map.setZoom(15);
            }
        })
        .catch((err) => {
            console.error("Google Maps API load failed:", err);
            wrapper.html(
                `<div class="alert alert-danger" style="margin: 8px 0;">
                    ${__("Failed to load Google Maps. Please check your Google Map Key and network connection.")}
                </div>`
            );
        });
}

function sync_route_map_display(frm) {
    frappe.call({
        method: "tq_erphr.tq_erphr.doctype.executive_expense_manager.executive_expense_manager.get_route_map_config",
        callback(r) {
            const config = (r && r.message) || {};
            const use_google_maps = config.routing_provider === "Google Maps";

            frm.toggle_display("employee_route", !use_google_maps);
            frm.toggle_display("employee_route_map_html", use_google_maps);

            if (use_google_maps) {
                render_google_route_map(frm, config.google_map_key || "");
            } else {
                apply_route_map_styles(frm);
            }
        }
    });
}

frappe.ui.form.on("Executive Expense Manager", {
    refresh(frm) {
        sync_route_map_display(frm);
    },

    refresh_map(frm) {
        frm.call("build_route_polyline")
            .then(() => {
                frm.reload_doc();
            });
    }
});
