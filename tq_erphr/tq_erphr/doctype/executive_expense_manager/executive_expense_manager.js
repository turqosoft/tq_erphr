function make_distance_label_html(label, color) {
    const badge_color = color || "#2563eb";
    return `<div style="background: rgba(255, 255, 255, 0.96); border: 1.5px solid ${badge_color}; border-radius: 10px; color: #111827; font-size: 10px; font-weight: 700; line-height: 1.1; padding: 2px 7px; box-shadow: 0 2px 6px rgba(0, 0, 0, 0.2); white-space: nowrap; display: inline-flex; align-items: center; gap: 4px;"><span style="width: 6px; height: 6px; border-radius: 50%; background: ${badge_color}; display: inline-block;"></span><span>${frappe.utils.escape_html(label || "")}</span></div>`;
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
            div.style.transform = this.options.transform || "translate(-50%, -50%)";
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
            this.offsetX = 0;
            this.offsetY = 0;
            const panes = this.getPanes();
            const target_pane = this.options.pane && panes[this.options.pane]
                ? panes[this.options.pane]
                : panes.overlayMouseTarget;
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
                this.div.style.left = `${point.x + (this.offsetX || 0)}px`;
                this.div.style.top = `${point.y + (this.offsetY || 0)}px`;
            }
        }

        getAnchorPixel() {
            const projection = this.getProjection();
            if (!projection) {
                return null;
            }
            return projection.fromLatLngToDivPixel(this.position);
        }

        getDimensions() {
            if (!this.div) {
                return { width: 76, height: 22 };
            }
            return {
                width: this.div.offsetWidth || 76,
                height: this.div.offsetHeight || 22
            };
        }

        setPlacement(offsetX, offsetY, visible) {
            this.offsetX = offsetX;
            this.offsetY = offsetY;
            if (this.div) {
                this.div.style.display = visible ? "" : "none";
                this.div.style.transform = "translate(0, 0)";
            }
            this.draw();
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
    if (wrapper.data("eem_anim_stop")) {
        wrapper.data("eem_anim_stop")();
    }
    wrapper.empty();

    if (!api_key) {
        wrapper.html(
            `<div class="alert alert-warning" style="margin: 8px 0;">
                ${__("Google Map Key is not configured in TQ ERPHRHR Settings.")}
            </div>`
        );
        return;
    }

    const toolbar = $(`
        <div class="eem-route-toolbar" style="display: flex; flex-direction: column; gap: 8px; padding: 8px 10px; margin-bottom: 8px; background: var(--fg-color, #fff); border: 1px solid var(--border-color, #d1d8dd); border-radius: 8px;">
            <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;">
                <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                    <button type="button" class="btn btn-xs btn-primary eem-anim-play">${__("Play Route")}</button>
                    <button type="button" class="btn btn-xs btn-default eem-anim-replay">${__("Replay")}</button>
                    <select class="form-control input-xs eem-anim-speed" style="width: auto; height: 24px; padding: 2px 6px; font-size: 11px;">
                        <option value="0.25">0.25x</option>
                        <option value="0.5">0.5x</option>
                        <option value="1" selected>1x</option>
                        <option value="2">2x</option>
                        <option value="5">5x</option>
                    </select>
                    <input type="range" class="eem-anim-scrubber" min="0" max="1000" value="0" style="width: 110px; height: 18px; accent-color: #2563eb; cursor: pointer;" title="${__("Scrub route progress")}" />
                    <button type="button" class="btn btn-xs btn-default eem-anim-follow" title="${__("Auto-follow vehicle camera")}">${__("Follow")}</button>
                    <span class="eem-anim-status text-muted" style="font-size: 11px; font-weight: 600; margin-left: 2px;"></span>
                </div>
                <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                    <span class="eem-trip-summary text-muted" style="font-size: 11px; font-weight: 600;"></span>
                    <button type="button" class="btn btn-xs btn-default eem-map-expand">${__("Expand")}</button>
                </div>
            </div>
            <div class="eem-leg-strip" style="display: flex; align-items: center; gap: 5px; flex-wrap: wrap;"></div>
        </div>
    `).appendTo(wrapper);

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
                fullscreenControl: true,
                styles: [
                    {
                        featureType: "poi",
                        elementType: "labels",
                        stylers: [{ visibility: "off" }]
                    }
                ]
            });

            const features = (geojson && Array.isArray(geojson.features)) ? geojson.features : [];
            if (!features.length) {
                return;
            }

            const bounds = new google.maps.LatLngBounds();
            const info_window = new google.maps.InfoWindow();
            const marker_offsets = {};
            const offset_step = 0.00005;
            const marker_overlays = [];
            const label_overlays = [];
            const animation_legs = [];
            let point_count = 0;
            let last_latlng = null;

            const valid_sites = (frm.doc.employee_site_tracking || []).filter(
                (r) => r.site_lat && r.site_long
            );

            function format_time_short(t) {
                if (!t) {
                    return "";
                }
                const parts = String(t).split(":");
                return parts.length >= 2 ? `${parts[0]}:${parts[1]}` : String(t);
            }

            function format_duration(t1, t2) {
                if (!t1 || !t2) {
                    return "";
                }
                const to_mins = (t) => {
                    const p = String(t).split(":").map(Number);
                    return (p[0] || 0) * 60 + (p[1] || 0);
                };
                const diff = to_mins(t2) - to_mins(t1);
                if (diff <= 0) {
                    return "";
                }
                const hrs = Math.floor(diff / 60);
                const mins = diff % 60;
                return hrs > 0 ? `${hrs}h ${mins}m` : `${mins}m`;
            }

            function gmaps_link(pos) {
                const lat = typeof pos.lat === "function" ? pos.lat() : pos.lat;
                const lng = typeof pos.lng === "function" ? pos.lng() : pos.lng;
                return `https://www.google.com/maps?q=${encodeURIComponent(`${lat},${lng}`)}`;
            }

            function build_stop_info_html(title, pos) {
                const esc = frappe.utils.escape_html;
                const rows = [];

                if (title === "Start Location") {
                    if (frm.doc.start_time) {
                        rows.push(`<div><b>${__("Start Time")}:</b> ${esc(format_time_short(frm.doc.start_time))}</div>`);
                    }
                    if (frm.doc.start_odometerkm) {
                        rows.push(`<div><b>${__("Start Odometer")}:</b> ${esc(String(frm.doc.start_odometerkm))} km</div>`);
                    }
                } else if (title.startsWith("Site ")) {
                    const site_num = parseInt((title.match(/^Site (\d+)/) || [])[1], 10);
                    const site_row = site_num ? valid_sites[site_num - 1] : null;
                    if (site_row) {
                        if (site_row.location_name || site_row.address) {
                            rows.push(`<div style="color: #4b5563; margin-bottom: 3px;">${esc(site_row.location_name || site_row.address)}</div>`);
                        }
                        const t_in = format_time_short(site_row.checkin_time);
                        const t_out = format_time_short(site_row.checkout_time);
                        const dur = format_duration(site_row.checkin_time, site_row.checkout_time);
                        if (t_in || t_out) {
                            const dur_badge = dur ? ` <span style="background: #eff6ff; color: #1d4ed8; padding: 1px 5px; border-radius: 6px; font-weight: 600;">${esc(dur)}</span>` : "";
                            rows.push(`<div><b>${__("Visit")}:</b> ${esc(t_in || "?")} → ${esc(t_out || __("Open"))}${dur_badge}</div>`);
                        }
                        const gps_d = Number(site_row.distance_travelled || 0);
                        const act_d = Number(site_row.actual_distance || 0);
                        if (act_d || gps_d) {
                            const mismatch = act_d && gps_d && Math.abs(act_d - gps_d) > 0.5
                                ? ` <span style="color: #b45309;">(GPS: ${gps_d.toFixed(2)} km)</span>`
                                : "";
                            rows.push(`<div><b>${__("Distance")}:</b> ${(act_d || gps_d).toFixed(2)} km${mismatch}</div>`);
                        }
                    }
                } else if (title === "End Location") {
                    if (frm.doc.end_time) {
                        rows.push(`<div><b>${__("End Time")}:</b> ${esc(format_time_short(frm.doc.end_time))}</div>`);
                    }
                    const end_d = Number(frm.doc.actual_end_distance || frm.doc.end_distance_travelled || 0);
                    if (end_d) {
                        rows.push(`<div><b>${__("Last Leg")}:</b> ${end_d.toFixed(2)} km</div>`);
                    }
                    if (frm.doc.end_narration) {
                        rows.push(`<div style="color: #4b5563;">${esc(frm.doc.end_narration)}</div>`);
                    }
                }

                const link_html = pos
                    ? `<div style="margin-top: 5px;"><a href="${gmaps_link(pos)}" target="_blank" rel="noopener" style="font-size: 11px; color: #2563eb; font-weight: 600;">${__("Open in Google Maps")} ↗</a></div>`
                    : "";

                return `
                    <div style="font-size: 12px; line-height: 1.45; max-width: 240px;">
                        <div style="font-weight: 700; color: #111827; margin-bottom: 4px;">${esc(title)}</div>
                        ${rows.join("")}
                        ${link_html}
                    </div>
                `;
            }

            function open_info(pos, title, is_plain = false) {
                const html = is_plain
                    ? `<div style="font-weight: 600; font-size: 12px;">${frappe.utils.escape_html(title)}</div>`
                    : build_stop_info_html(title, pos);
                info_window.setContent(html);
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
                    const casing_line = new google.maps.Polyline({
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

                    animation_legs.push({
                        leg_index: properties.leg_index || (animation_legs.length + 1),
                        color: leg_color,
                        distance: Number(properties.distance || 0),
                        path,
                        orig_path: path.slice(),
                        casing_line,
                        route_line
                    });

                    if (properties.leg_index || properties.distance) {
                        route_line.addListener("click", (e) => {
                            const leg_title = properties.leg_index ? `Leg ${properties.leg_index}` : "Travel Route";
                            const dist_text = properties.distance ? ` — ${Number(properties.distance).toFixed(3)} km` : "";
                            open_info(e.latLng, `${leg_title}${dist_text}`, true);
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
                        const label_ov = create_google_html_overlay(
                            pos,
                            make_distance_label_html(properties.distance_label || "", properties.color),
                            map,
                            {
                                pane: "overlayMouseTarget",
                                zIndex: 15,
                                clickable: false,
                                transform: "translate(16px, -50%)"
                            }
                        );
                        label_ov.leg_index = properties.leg_index || (label_overlays.length + 1);
                        label_overlays.push(label_ov);
                    } else if (name === "Start Location") {
                        marker_overlays.push(
                            create_google_html_overlay(
                                pos,
                                make_route_marker_html("S", "#00a83b", "circle"),
                                map,
                                {
                                    pane: "overlayMouseTarget",
                                    title: name,
                                    zIndex: 35,
                                    clickable: true,
                                    onClick: (p) => open_info(p, name)
                                }
                            )
                        );
                    } else if (name.startsWith("Site ")) {
                        const site_index = (name.match(/^Site (\d+)/) || [])[1] || "";
                        marker_overlays.push(
                            create_google_html_overlay(
                                pos,
                                make_route_marker_html(site_index, "#0066ff", "circle"),
                                map,
                                {
                                    pane: "overlayMouseTarget",
                                    title: name,
                                    zIndex: 30,
                                    clickable: true,
                                    onClick: (p) => open_info(p, name)
                                }
                            )
                        );
                    } else if (name === "End Location") {
                        marker_overlays.push(
                            create_google_html_overlay(
                                pos,
                                make_route_marker_html("E", "#d93025", "diamond"),
                                map,
                                {
                                    pane: "overlayMouseTarget",
                                    title: name,
                                    zIndex: 35,
                                    clickable: true,
                                    onClick: (p) => open_info(p, name)
                                }
                            )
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

            let selected_leg_idx = null; // null = All Legs, 0..N-1 = specific leg

            function boxes_overlap(a, b, pad = 4) {
                return !(
                    a.right + pad < b.left ||
                    a.left - pad > b.right ||
                    a.bottom + pad < b.top ||
                    a.top - pad > b.bottom
                );
            }

            function layout_distance_labels() {
                const occupied = [];
                marker_overlays.forEach((ov, idx) => {
                    if (selected_leg_idx !== null && idx !== selected_leg_idx && idx !== selected_leg_idx + 1) {
                        return;
                    }
                    const pt = ov.getAnchorPixel();
                    if (!pt) {
                        return;
                    }
                    occupied.push({
                        left: pt.x - 16,
                        top: pt.y - 16,
                        right: pt.x + 16,
                        bottom: pt.y + 16
                    });
                });

                const active_leg_number = selected_leg_idx !== null && animation_legs[selected_leg_idx]
                    ? animation_legs[selected_leg_idx].leg_index
                    : null;

                label_overlays.forEach((ov) => {
                    if (active_leg_number !== null && ov.leg_index !== active_leg_number) {
                        ov.setPlacement(0, 0, false);
                        return;
                    }
                    const pt = ov.getAnchorPixel();
                    if (!pt) {
                        return;
                    }
                    const { width, height } = ov.getDimensions();
                    const candidates = [
                        [18, -height / 2],
                        [-width - 18, -height / 2],
                        [-width / 2, -height - 14],
                        [-width / 2, 14],
                        [18, -height - 10],
                        [18, 12],
                        [-width - 18, -height - 10],
                        [-width - 18, 12]
                    ];

                    let placed = false;
                    for (const [dx, dy] of candidates) {
                        const box = {
                            left: pt.x + dx,
                            top: pt.y + dy,
                            right: pt.x + dx + width,
                            bottom: pt.y + dy + height
                        };
                        if (!occupied.some((occ) => boxes_overlap(box, occ))) {
                            ov.setPlacement(dx, dy, true);
                            occupied.push(box);
                            placed = true;
                            break;
                        }
                    }

                    if (!placed) {
                        ov.setPlacement(0, 0, active_leg_number !== null);
                    }
                });
            }

            function create_dotted_connector(p1, p2, color) {
                return new google.maps.Polyline({
                    path: [p1, p2],
                    strokeOpacity: 0,
                    zIndex: 1,
                    icons: [
                        {
                            icon: {
                                path: google.maps.SymbolPath.CIRCLE,
                                scale: 2,
                                fillColor: color || "#4b5563",
                                fillOpacity: 0.9,
                                strokeColor: "#ffffff",
                                strokeWeight: 0.8
                            },
                            offset: "0",
                            repeat: "8px"
                        }
                    ],
                    map
                });
            }

            function sync_leg_connectors(leg, leg_idx, active_path, visible = true) {
                const start_ov = marker_overlays[leg_idx];
                const end_ov = marker_overlays[leg_idx + 1];
                const min_gap_deg = 0.00002; // ~2m

                if (start_ov && active_path.length) {
                    const road_start = active_path[0];
                    const gap = Math.hypot(
                        start_ov.position.lat() - road_start.lat(),
                        start_ov.position.lng() - road_start.lng()
                    );
                    if (gap > min_gap_deg) {
                        if (!leg._start_conn) {
                            leg._start_conn = create_dotted_connector(start_ov.position, road_start, leg.color);
                        } else {
                            leg._start_conn.setPath([start_ov.position, road_start]);
                        }
                        leg._start_conn.setMap(visible ? map : null);
                    } else if (leg._start_conn) {
                        leg._start_conn.setMap(null);
                    }
                }

                if (end_ov && active_path.length) {
                    const road_end = active_path[active_path.length - 1];
                    const gap = Math.hypot(
                        end_ov.position.lat() - road_end.lat(),
                        end_ov.position.lng() - road_end.lng()
                    );
                    if (gap > min_gap_deg) {
                        if (!leg._end_conn) {
                            leg._end_conn = create_dotted_connector(road_end, end_ov.position, leg.color);
                        } else {
                            leg._end_conn.setPath([road_end, end_ov.position]);
                        }
                        leg._end_conn.setMap(visible ? map : null);
                    } else if (leg._end_conn) {
                        leg._end_conn.setMap(null);
                    }
                }
            }

            animation_legs.forEach((leg, leg_idx) => {
                sync_leg_connectors(leg, leg_idx, leg.orig_path, true);
            });

            function offset_overlapping_legs() {
                if (animation_legs.length < 2) {
                    return;
                }

                // When a single leg is isolated, draw it on the exact road without offset
                if (selected_leg_idx !== null) {
                    const active = animation_legs[selected_leg_idx];
                    if (active) {
                        active.casing_line.setPath(active.orig_path);
                        active.route_line.setPath(active.orig_path);
                        sync_leg_connectors(active, selected_leg_idx, active.orig_path, true);
                    }
                    return;
                }

                const projection = map.getProjection();
                const zoom = map.getZoom();
                if (!projection || zoom === undefined) {
                    return;
                }

                const scale = Math.pow(2, zoom);
                const cell_deg = 0.0004; // ~44m grid cell for overlap detection
                const seen_cells = new Map(); // cell_key -> Set of leg indices

                function cell_key(lat, lng) {
                    return `${Math.round(lat / cell_deg)},${Math.round(lng / cell_deg)}`;
                }

                function get_overlap_count(lat, lng, current_leg_idx) {
                    const base_lat = Math.round(lat / cell_deg);
                    const base_lng = Math.round(lng / cell_deg);
                    const matched_legs = new Set();
                    for (let d_lat = -1; d_lat <= 1; d_lat++) {
                        for (let d_lng = -1; d_lng <= 1; d_lng++) {
                            const key = `${base_lat + d_lat},${base_lng + d_lng}`;
                            const legs_in_cell = seen_cells.get(key);
                            if (legs_in_cell) {
                                legs_in_cell.forEach((idx) => {
                                    if (idx < current_leg_idx) {
                                        matched_legs.add(idx);
                                    }
                                });
                            }
                        }
                    }
                    return matched_legs.size;
                }

                animation_legs.forEach((leg, leg_idx) => {
                    const pts = leg.orig_path;
                    if (leg_idx === 0) {
                        leg.casing_line.setPath(pts);
                        leg.route_line.setPath(pts);
                    } else {
                        const world_pts = pts.map((p) => projection.fromLatLngToPoint(p));
                        const shifted = pts.map((p, i) => {
                            const overlap_count = get_overlap_count(p.lat(), p.lng(), leg_idx);
                            if (!overlap_count) {
                                return p;
                            }

                            const prev = world_pts[Math.max(0, i - 1)];
                            const next = world_pts[Math.min(world_pts.length - 1, i + 1)];
                            const dx = next.x - prev.x;
                            const dy = next.y - prev.y;
                            const len = Math.hypot(dx, dy);
                            if (!len) {
                                return p;
                            }

                            // Alternate sides (+4.5px, -4.5px, +9px, -9px...)
                            const lane_sign = overlap_count % 2 === 1 ? 1 : -1;
                            const lane_tier = Math.ceil(overlap_count / 2);
                            const px_offset = lane_sign * lane_tier * 4.5;
                            const world_offset = px_offset / scale;

                            const nx = -dy / len;
                            const ny = dx / len;
                            const wp = world_pts[i];
                            return projection.fromPointToLatLng(
                                new google.maps.Point(wp.x + nx * world_offset, wp.y + ny * world_offset)
                            );
                        });
                        leg.casing_line.setPath(shifted);
                        leg.route_line.setPath(shifted);
                        sync_leg_connectors(leg, leg_idx, shifted, true);
                    }

                    pts.forEach((p) => {
                        const key = cell_key(p.lat(), p.lng());
                        if (!seen_cells.has(key)) {
                            seen_cells.set(key, new Set());
                        }
                        seen_cells.get(key).add(leg_idx);
                    });
                });
            }

            map.addListener("idle", () => {
                offset_overlapping_legs();
                layout_distance_labels();
            });

            // ---------------- Interactive Leg Strip & Start-to-Finish Animation ----------------
            const leg_strip = toolbar.find(".eem-leg-strip");
            const play_btn = toolbar.find(".eem-anim-play");
            const replay_btn = toolbar.find(".eem-anim-replay");
            const speed_select = toolbar.find(".eem-anim-speed");
            const scrubber = toolbar.find(".eem-anim-scrubber");
            const follow_btn = toolbar.find(".eem-anim-follow");
            const summary_el = toolbar.find(".eem-trip-summary");
            const expand_btn = toolbar.find(".eem-map-expand");
            const status_el = toolbar.find(".eem-anim-status");

            let is_expanded = false;
            expand_btn.on("click", () => {
                is_expanded = !is_expanded;
                $(map_el).css("height", is_expanded ? "75vh" : "450px");
                expand_btn.text(is_expanded ? __("Collapse") : __("Expand"));
                google.maps.event.trigger(map, "resize");
                layout_distance_labels();
            });

            const total_dist = Number(frm.doc.total_distance || 0);
            const odo_dist = Number(frm.doc.odometer_distance || 0);
            const summary_parts = [
                `${__("Stops")}: ${valid_sites.length}`,
                `${__("Route")}: ${total_dist.toFixed(2)} km`
            ];
            if (odo_dist > 0) {
                summary_parts.push(`${__("Odometer")}: ${odo_dist.toFixed(2)} km`);
            }
            summary_el.text(summary_parts.join("  |  "));

            if (!animation_legs.length) {
                toolbar.hide();
            } else {
                const flat_segments = [];
                let total_len = 0;

                const stop_names = [];
                if (frm.doc.start_lat && frm.doc.start_long) {
                    stop_names.push(__("Start"));
                }
                valid_sites.forEach((s, i) => {
                    stop_names.push(s.customer || s.site || `${__("Site")} ${i + 1}`);
                });
                if (frm.doc.end_lat && frm.doc.end_long) {
                    stop_names.push(__("End"));
                }

                const prev_leg_btn = $(`<button type="button" class="btn btn-xs btn-default" style="border-radius: 12px; padding: 2px 7px; font-size: 10px; font-weight: 700;" title="${__("Previous leg")}">◀</button>`)
                    .on("click", () => {
                        if (selected_leg_idx === null) {
                            select_leg(animation_legs.length - 1);
                        } else if (selected_leg_idx > 0) {
                            select_leg(selected_leg_idx - 1);
                        } else {
                            select_leg(null);
                        }
                    });
                leg_strip.append(prev_leg_btn);

                const all_legs_chip = $(`<button type="button" class="btn btn-xs" style="background: #111827; border: 1.5px solid #111827; color: #ffffff; border-radius: 12px; padding: 2px 9px; font-size: 10px; font-weight: 700;">${__("All")}</button>`)
                    .on("click", () => {
                        select_leg(null);
                    });
                leg_strip.append(all_legs_chip);

                function select_leg(target_idx) {
                    if (target_idx !== null && selected_leg_idx === target_idx) {
                        selected_leg_idx = null;
                    } else {
                        selected_leg_idx = target_idx;
                    }

                    const is_all = selected_leg_idx === null;
                    all_legs_chip.css({
                        background: is_all ? "#111827" : "#ffffff",
                        color: is_all ? "#ffffff" : "#111827"
                    });

                    animation_legs.forEach((l, idx) => {
                        const visible = is_all || idx === selected_leg_idx;
                        l.casing_line.setMap(visible ? map : null);
                        l.route_line.setMap(visible ? map : null);
                        if (l._start_conn) {
                            l._start_conn.setMap(visible ? map : null);
                        }
                        if (l._end_conn) {
                            l._end_conn.setMap(visible ? map : null);
                        }
                        if (l._chip) {
                            l._chip.css({
                                background: !is_all && idx === selected_leg_idx ? l.color : "#ffffff",
                                color: !is_all && idx === selected_leg_idx ? "#ffffff" : "#111827"
                            });
                            l._chip.find(".eem-chip-dot").css(
                                "background",
                                !is_all && idx === selected_leg_idx ? "#ffffff" : l.color
                            );
                        }
                    });

                    marker_overlays.forEach((ov, idx) => {
                        const visible = is_all || idx === selected_leg_idx || idx === selected_leg_idx + 1;
                        if (ov.div) {
                            ov.div.style.display = visible ? "" : "none";
                        }
                    });

                    if (is_all) {
                        if (point_count > 1) {
                            map.fitBounds(bounds, 40);
                        }
                    } else if (animation_legs[selected_leg_idx]) {
                        map.fitBounds(animation_legs[selected_leg_idx]._bounds, 60);
                    }

                    offset_overlapping_legs();
                    layout_distance_labels();

                    if (typeof stop_anim === "function") {
                        stop_anim();
                        progress = 0;
                        scrubber.val(0);
                        if (mover_overlay) {
                            mover_overlay.update(0, 0, 0, null, false);
                        }
                        status_el.text("");
                    }
                }

                function get_leg_audit_warning(leg_idx) {
                    if (leg_idx < valid_sites.length) {
                        const site_row = valid_sites[leg_idx];
                        const gps_d = Number(site_row.distance_travelled || 0);
                        const act_d = Number(site_row.actual_distance || 0);
                        if (act_d && gps_d && Math.abs(act_d - gps_d) > 0.5) {
                            return `${__("Actual")} (${act_d.toFixed(2)} km) ≠ GPS (${gps_d.toFixed(2)} km)`;
                        }
                        if (site_row.checkin_time && !site_row.checkout_time) {
                            return __("Missing check-out time");
                        }
                    } else if (frm.doc.end_lat && frm.doc.end_long) {
                        const gps_end = Number(frm.doc.end_distance_travelled || 0);
                        const act_end = Number(frm.doc.actual_end_distance || 0);
                        if (act_end && gps_end && Math.abs(act_end - gps_end) > 0.5) {
                            return `${__("Actual")} (${act_end.toFixed(2)} km) ≠ GPS (${gps_end.toFixed(2)} km)`;
                        }
                    }
                    return "";
                }

                animation_legs.forEach((leg, leg_idx) => {
                    const leg_bounds = new google.maps.LatLngBounds();
                    leg.path.forEach((p) => leg_bounds.extend(p));
                    leg._bounds = leg_bounds;

                    const from_label = stop_names[leg_idx] || `${__("Stop")} ${leg_idx + 1}`;
                    const to_label = stop_names[leg_idx + 1] || `${__("Stop")} ${leg_idx + 2}`;
                    const audit_warn = get_leg_audit_warning(leg_idx);
                    const chip_title = `${from_label} → ${to_label}${audit_warn ? ` | ⚠ ${audit_warn}` : ""}`;

                    const chip = $(`<button type="button" class="btn btn-xs" title="${frappe.utils.escape_html(chip_title)}" style="background: #fff; border: 1.5px solid ${leg.color}; color: #111827; border-radius: 12px; padding: 2px 8px; font-size: 10px; font-weight: 700; display: inline-flex; align-items: center; gap: 4px;"></button>`)
                        .append(`<span class="eem-chip-dot" style="width: 7px; height: 7px; border-radius: 50%; background: ${leg.color};"></span>`)
                        .append(`<span>${leg.leg_index}: ${leg.distance ? leg.distance.toFixed(2) + " km" : "Leg"}</span>`)
                        .on("click", () => {
                            select_leg(leg_idx);
                        })
                        .on("mouseenter", () => {
                            leg.casing_line.setOptions({ zIndex: 19 });
                            leg.route_line.setOptions({ zIndex: 20, strokeWeight: 6.5 });
                        })
                        .on("mouseleave", () => {
                            leg.casing_line.setOptions({ zIndex: 1 });
                            leg.route_line.setOptions({ zIndex: 2, strokeWeight: 4.5 });
                        });
                    if (audit_warn) {
                        chip.append(`<span style="color: #d97706; font-size: 10px;">⚠</span>`);
                    }
                    leg_strip.append(chip);
                    leg._chip = chip;

                    leg._start_dist = total_len;
                    for (let i = 0; i < leg.path.length - 1; i++) {
                        const p1 = leg.path[i];
                        const p2 = leg.path[i + 1];
                        const seg_len = Math.hypot(p2.lat() - p1.lat(), p2.lng() - p1.lng());
                        if (seg_len > 0) {
                            flat_segments.push({
                                leg_idx,
                                leg,
                                p1,
                                p2,
                                start_dist: total_len,
                                len: seg_len
                            });
                            total_len += seg_len;
                        }
                    }
                    leg._end_dist = total_len;
                    leg._len = leg._end_dist - leg._start_dist;
                });

                const next_leg_btn = $(`<button type="button" class="btn btn-xs btn-default" style="border-radius: 12px; padding: 2px 7px; font-size: 10px; font-weight: 700;" title="${__("Next leg")}">▶</button>`)
                    .on("click", () => {
                        if (selected_leg_idx === null) {
                            select_leg(0);
                        } else if (selected_leg_idx < animation_legs.length - 1) {
                            select_leg(selected_leg_idx + 1);
                        } else {
                            select_leg(null);
                        }
                    });
                leg_strip.append(next_leg_btn);

                const is_two_wheeler = (frm.doc.vehicle_type || "").trim().toLowerCase() === "two wheeler";

                function make_vehicle_svg_html(color) {
                    const body = color || "#2563eb";
                    if (is_two_wheeler) {
                        return `
                            <svg width="36" height="44" viewBox="0 0 36 44" xmlns="http://www.w3.org/2000/svg" style="filter: drop-shadow(0 2px 4px rgba(0,0,0,0.45)); display: block;">
                                <!-- Front & Rear Tires -->
                                <rect x="15" y="2" width="6" height="10" rx="3" fill="#1f2937"/>
                                <rect x="15" y="31" width="6" height="10" rx="3" fill="#1f2937"/>
                                <!-- Front Headlight -->
                                <ellipse cx="18" cy="7.5" rx="3.2" ry="2" fill="#fef08a" stroke="#ca8a04" stroke-width="0.7"/>
                                <!-- Handlebars & Grips -->
                                <path d="M 6 12 Q 18 9 30 12" stroke="#374151" stroke-width="2.6" stroke-linecap="round" fill="none"/>
                                <rect x="4" y="10.5" width="4.5" height="3" rx="1.2" fill="#111827"/>
                                <rect x="27.5" y="10.5" width="4.5" height="3" rx="1.2" fill="#111827"/>
                                <!-- Side Mirrors -->
                                <ellipse cx="8" cy="8.5" rx="2.3" ry="1.4" fill="#9ca3af" stroke="#374151" stroke-width="0.7"/>
                                <ellipse cx="28" cy="8.5" rx="2.3" ry="1.4" fill="#9ca3af" stroke="#374151" stroke-width="0.7"/>
                                <!-- Bike/Scooter Body & Tank -->
                                <path d="M 13.5 9 C 13.5 6.5 22.5 6.5 22.5 9 L 23 18 C 23 20 21.5 22 21.5 24 L 21 34 C 21 36 15 36 15 34 L 14.5 24 C 14.5 22 13 20 13 18 Z" fill="${body}" stroke="#ffffff" stroke-width="1.3"/>
                                <!-- Fuel Tank / Front Shield Highlight -->
                                <ellipse cx="18" cy="15.5" rx="3.2" ry="4" fill="#ffffff" fill-opacity="0.28"/>
                                <!-- Seat -->
                                <path d="M 14.2 21 C 14.2 19.5 21.8 19.5 21.8 21 L 21.3 32 C 21.3 33.5 14.7 33.5 14.7 32 Z" fill="#1f2937"/>
                                <!-- Taillight -->
                                <rect x="16" y="34.5" width="4" height="2" rx="1" fill="#ef4444"/>
                            </svg>
                        `;
                    }

                    return `
                        <svg width="36" height="44" viewBox="0 0 36 44" xmlns="http://www.w3.org/2000/svg" style="filter: drop-shadow(0 2px 5px rgba(0,0,0,0.45)); display: block;">
                            <!-- 4 Wheels -->
                            <rect x="4" y="8" width="3.5" height="8" rx="1.5" fill="#111827"/>
                            <rect x="28.5" y="8" width="3.5" height="8" rx="1.5" fill="#111827"/>
                            <rect x="4" y="28" width="3.5" height="8" rx="1.5" fill="#111827"/>
                            <rect x="28.5" y="28" width="3.5" height="8" rx="1.5" fill="#111827"/>
                            <!-- Side Mirrors -->
                            <path d="M 6.5 14 L 3.5 15 L 4 17 L 7 16.5 Z" fill="${body}" stroke="#ffffff" stroke-width="0.8"/>
                            <path d="M 29.5 14 L 32.5 15 L 32 17 L 29 16.5 Z" fill="${body}" stroke="#ffffff" stroke-width="0.8"/>
                            <!-- Car Body -->
                            <rect x="6.5" y="3" width="23" height="38" rx="7" fill="${body}" stroke="#ffffff" stroke-width="1.5"/>
                            <!-- Hood Lines -->
                            <path d="M 11 6 L 12 13 M 25 6 L 24 13" stroke="#ffffff" stroke-opacity="0.35" stroke-width="1" stroke-linecap="round"/>
                            <!-- Front Windshield -->
                            <path d="M 9.5 13.5 C 12 11.5 24 11.5 26.5 13.5 L 25 19.5 C 22 18.5 14 18.5 11 19.5 Z" fill="#1e293b"/>
                            <path d="M 11.5 14 L 15 13.2 L 13.5 18.2 L 11.8 18.5 Z" fill="#94a3b8" fill-opacity="0.45"/>
                            <!-- Roof -->
                            <rect x="10.5" y="19.5" width="15" height="10.5" rx="2.5" fill="${body}" stroke="#ffffff" stroke-opacity="0.4" stroke-width="0.8"/>
                            <!-- Rear Windshield -->
                            <path d="M 11 30.5 C 14 31.3 22 31.3 25 30.5 L 26 35 C 23 36.5 13 36.5 10 35 Z" fill="#1e293b"/>
                            <!-- Headlights -->
                            <ellipse cx="10.5" cy="5.5" rx="2.3" ry="1.3" fill="#fef08a"/>
                            <ellipse cx="25.5" cy="5.5" rx="2.3" ry="1.3" fill="#fef08a"/>
                            <!-- Taillights -->
                            <rect x="9" y="38.5" width="4.5" height="1.8" rx="0.8" fill="#ef4444"/>
                            <rect x="22.5" y="38.5" width="4.5" height="1.8" rx="0.8" fill="#ef4444"/>
                        </svg>
                    `;
                }

                class VehicleOverlay extends google.maps.OverlayView {
                    constructor(pos) {
                        super();
                        this.position = pos;
                        this.heading = 0;
                        this.color = animation_legs[0].color;
                        this.visible = false;
                        this.div = null;
                    }

                    onAdd() {
                        const div = document.createElement("div");
                        div.style.position = "absolute";
                        div.style.zIndex = "50";
                        div.style.pointerEvents = "none";
                        div.style.display = this.visible ? "block" : "none";
                        div.style.transformOrigin = "50% 50%";
                        div.innerHTML = make_vehicle_svg_html(this.color);
                        this.div = div;
                        this.getPanes().overlayMouseTarget.appendChild(div);
                    }

                    draw() {
                        if (!this.div || !this.visible) {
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
                            this.div.style.transform = `translate(-50%, -50%) rotate(${this.heading}deg)`;
                        }
                    }

                    update(lat, lng, heading, color, visible) {
                        this.position = new google.maps.LatLng(lat, lng);
                        this.heading = heading;
                        this.visible = visible;
                        if (this.div) {
                            this.div.style.display = visible ? "block" : "none";
                            if (color && color !== this.color) {
                                this.color = color;
                                this.div.innerHTML = make_vehicle_svg_html(color);
                            }
                        }
                        this.draw();
                    }

                    onRemove() {
                        if (this.div && this.div.parentNode) {
                            this.div.parentNode.removeChild(this.div);
                            this.div = null;
                        }
                    }
                }

                const mover_overlay = new VehicleOverlay(animation_legs[0].path[0]);
                mover_overlay.setMap(map);

                let anim_raf = null;
                let anim_playing = false;
                let auto_follow = false;
                let progress = 0; // 0..1
                let last_ts = null;

                follow_btn.on("click", () => {
                    auto_follow = !auto_follow;
                    follow_btn.toggleClass("btn-info", auto_follow).toggleClass("btn-default", !auto_follow);
                });

                scrubber.on("input", () => {
                    stop_anim();
                    progress = parseFloat(scrubber.val() || "0") / 1000;
                    update_mover(progress);
                });

                function compute_heading(p1, p2) {
                    const d_lng = (p2.lng() - p1.lng()) * Math.cos((p1.lat() * Math.PI) / 180);
                    const d_lat = p2.lat() - p1.lat();
                    return (Math.atan2(d_lng, d_lat) * 180) / Math.PI;
                }

                function get_active_range() {
                    if (selected_leg_idx !== null && animation_legs[selected_leg_idx]) {
                        const active_leg = animation_legs[selected_leg_idx];
                        return {
                            start: active_leg._start_dist || 0,
                            len: active_leg._len || 0
                        };
                    }
                    return { start: 0, len: total_len };
                }

                function update_mover(t) {
                    const range = get_active_range();
                    if (!flat_segments.length || range.len <= 0) {
                        return;
                    }
                    const target_dist = range.start + Math.min(Math.max(t, 0), 1) * range.len;
                    let seg = flat_segments[flat_segments.length - 1];
                    for (let i = 0; i < flat_segments.length; i++) {
                        if (target_dist <= flat_segments[i].start_dist + flat_segments[i].len) {
                            seg = flat_segments[i];
                            break;
                        }
                    }

                    const frac = seg.len > 0 ? (target_dist - seg.start_dist) / seg.len : 0;
                    const lat = seg.p1.lat() + (seg.p2.lat() - seg.p1.lat()) * frac;
                    const lng = seg.p1.lng() + (seg.p2.lng() - seg.p1.lng()) * frac;
                    const heading = compute_heading(seg.p1, seg.p2);

                    mover_overlay.update(lat, lng, heading, seg.leg.color, true);
                    scrubber.val(Math.round(Math.min(Math.max(t, 0), 1) * 1000));
                    if (auto_follow && anim_playing) {
                        map.setCenter({ lat, lng });
                    }

                    status_el.text(`Leg ${seg.leg.leg_index}${seg.leg.distance ? ` (${seg.leg.distance.toFixed(2)} km)` : ""}`);
                    animation_legs.forEach((l, idx) => {
                        if (l._chip) {
                            l._chip.css("box-shadow", idx === seg.leg_idx ? `0 0 0 2px ${l.color}55` : "none");
                        }
                    });
                }

                function stop_anim() {
                    anim_playing = false;
                    if (anim_raf) {
                        cancelAnimationFrame(anim_raf);
                        anim_raf = null;
                    }
                    last_ts = null;
                    play_btn.text(__("Play Route"));
                }

                function step(ts) {
                    if (!anim_playing) {
                        return;
                    }
                    if (last_ts === null) {
                        last_ts = ts;
                    }
                    const dt = (ts - last_ts) / 1000;
                    last_ts = ts;

                    const speed = parseFloat(speed_select.val() || "1");
                    const range = get_active_range();
                    const ratio = total_len > 0 ? range.len / total_len : 1;
                    const zoom_slowdown = auto_follow ? (1 + Math.max(0, (map.getZoom() || 10) - 10) * 0.45) : 1;
                    const base_duration_sec = (selected_leg_idx !== null ? Math.max(6, 32 * ratio) : 32) * zoom_slowdown;
                    progress += (dt * speed) / base_duration_sec;

                    if (progress >= 1) {
                        update_mover(1);
                        stop_anim();
                        status_el.text(__("Completed"));
                        return;
                    }

                    update_mover(progress);
                    anim_raf = requestAnimationFrame(step);
                }

                play_btn.on("click", () => {
                    if (anim_playing) {
                        stop_anim();
                    } else {
                        if (progress >= 1) {
                            progress = 0;
                        }
                        anim_playing = true;
                        play_btn.text(__("Pause"));
                        anim_raf = requestAnimationFrame(step);
                    }
                });

                replay_btn.on("click", () => {
                    stop_anim();
                    progress = 0;
                    anim_playing = true;
                    play_btn.text(__("Pause"));
                    update_mover(0);
                    anim_raf = requestAnimationFrame(step);
                });

                wrapper.data("eem_anim_stop", stop_anim);
            }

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
