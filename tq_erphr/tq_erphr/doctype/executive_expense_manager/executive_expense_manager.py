# Copyright (c) 2025, Turqosoft Solutions Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
import math
from decimal import Decimal, ROUND_CEILING
from frappe.model.document import Document
from tq_erphr.geo import street_distance, reverse_geocode, get_routing_settings, get_google_route_legs


def round_actual_distance(distance):
    """Round distance up to the nearest 0.5 km (0.1-0.4 -> 0.5, >0.5 -> 1.0)."""
    d = Decimal(str(round(float(distance or 0), 3)))
    if d <= 0:
        return 0.0
    return float((d * Decimal("2")).to_integral_value(rounding=ROUND_CEILING) / Decimal("2"))


def format_clean_travel_label(label, default="Site"):
    raw = (label or default).strip()
    lower = raw.lower()
    if lower in ["start", "travel to start"]:
        return "Start"
    if lower in ["end", "end location", "travel to end", "travel to end location"]:
        return "End"
    if lower.startswith("travel to "):
        return raw[10:].strip()
    return raw


class ExecutiveExpenseManager(Document):
    def validate(self):
        self.calculate_site_distances()        
        self.calculate_odometer_distance()
        self.calculate_totals()
        self.build_route_polyline()
        self.fill_location_names()

    # def before_insert(self):
    #     self.validate_employee_has_checkin()

    # def before_submit(self):
    #     self.validate_employee_has_checkout()
    
    def before_save(self):
        
        self.add_travel_expensetype_and_rate()
        
        if self.end_lat and self.end_long:
            self.fetch_site_location()
            self.calculate_site_distances()        
            self.calculate_odometer_distance()
            self.calculate_totals()
            self.build_route_polyline()
            self.fill_location_names()

    def validate_employee_has_checkin(self):
        if not (self.employee and self.date):
            return

        if not self.has_employee_checkin(("IN", "CHECKIN")):
            frappe.throw(
                f"Executive Expense Manager can be created only if employee {self.employee} "
                f"has checked in on {self.date}."
            )

    def validate_employee_has_checkout(self):
        if not (self.employee and self.date):
            return

        if not self.has_employee_checkin(("OUT", "CHECKOUT")):
            frappe.throw(
                f"Executive Expense Manager can be submitted only if employee {self.employee} "
                f"has checked out on {self.date}."
            )

    def has_employee_checkin(self, log_types):
        start_datetime = f"{self.date} 00:00:00"
        end_datetime = f"{self.date} 23:59:59"

        return frappe.db.exists(
            "Employee Checkin",
            {
                "employee": self.employee,
                "log_type": ["in", log_types],
                "time": ["between", [start_datetime, end_datetime]]
            }
        )
    
    def add_travel_expensetype_and_rate(self):
        rate = 0.0
        travel_expense_type = None

        # 1. Check Sales Person (highest priority)
        sp_name = None
        if self.employee:
            sp_name = frappe.db.get_value("Sales Person", {"employee": self.employee, "enabled": 1}, "name")
            if not sp_name:
                emp_name = frappe.db.get_value("Employee", self.employee, "employee_name")
                if emp_name:
                    sp_name = frappe.db.get_value("Sales Person", {"sales_person_name": emp_name, "enabled": 1}, "name")

        if sp_name:
            sp_data = frappe.db.get_value(
                "Sales Person",
                sp_name,
                ["two_wheeler_rate_per_km", "four_wheeler_rate_per_km", "other_rate_per_km", "travel_expense_type"],
                as_dict=True
            )
            if sp_data:
                if self.vehicle_type == "Two Wheeler" and sp_data.get("two_wheeler_rate_per_km"):
                    rate = float(sp_data.two_wheeler_rate_per_km)
                elif self.vehicle_type == "Four Wheeler" and sp_data.get("four_wheeler_rate_per_km"):
                    rate = float(sp_data.four_wheeler_rate_per_km)
                elif self.vehicle_type == "Other" and sp_data.get("other_rate_per_km"):
                    rate = float(sp_data.other_rate_per_km)

                if sp_data.get("travel_expense_type"):
                    travel_expense_type = sp_data.travel_expense_type

        # 2. Check Designation (second priority)
        designation = frappe.db.get_value("Employee", self.employee, "designation") if self.employee else None
        if designation:
            desig_data = frappe.db.get_value(
                "Designation",
                designation,
                ["two_wheeler_rate_per_km", "four_wheeler_rate_per_km", "other_rate_per_km", "travel_expense_type"],
                as_dict=True
            )
            if desig_data:
                if rate <= 0:
                    if self.vehicle_type == "Two Wheeler" and desig_data.get("two_wheeler_rate_per_km"):
                        rate = float(desig_data.two_wheeler_rate_per_km)
                    elif self.vehicle_type == "Four Wheeler" and desig_data.get("four_wheeler_rate_per_km"):
                        rate = float(desig_data.four_wheeler_rate_per_km)
                    elif self.vehicle_type == "Other" and desig_data.get("other_rate_per_km"):
                        rate = float(desig_data.other_rate_per_km)

                if not travel_expense_type and desig_data.get("travel_expense_type"):
                    travel_expense_type = desig_data.travel_expense_type

        # 3. Fallback to TQ ERPHRHR Settings (lowest priority)
        if frappe.db.exists("DocType", "TQ ERPHRHR Settings"):
            hr_settings = frappe.get_single("TQ ERPHRHR Settings")
            if rate <= 0:
                if self.vehicle_type == "Two Wheeler":
                    rate = float(hr_settings.two_wheeler_rate_per_km or 0)
                elif self.vehicle_type == "Four Wheeler":
                    rate = float(hr_settings.four_wheeler_rate_per_km or 0)
                elif self.vehicle_type == "Other":
                    rate = float(hr_settings.other_rate_per_km or 0)

            if not travel_expense_type:
                travel_expense_type = hr_settings.travel_expense_type

        self.rate_per_km = rate
        self.travel_expense_type = travel_expense_type

    def fetch_site_location(self):
            """Fetch employee check-in/out entries and populate Employee Site Tracking child table."""
            
            if self.employee_site_tracking:
                # Do not overwrite existing data
                return
                
            if not self.employee:
                frappe.throw("Employee is required before fetching site locations.")

            if not (self.start_time and self.end_time and self.date):
                frappe.throw("Start time, end time and date are required.")

            # Clear existing child rows so data doesn't duplicate
            self.employee_site_tracking = []

            start_datetime = f"{self.date} {self.start_time}"
            end_datetime = f"{self.date} {self.end_time}"

            # Fetch matching employee checkins
            checkins = frappe.get_all(
                "Employee Checkin",
                filters={
                    "employee": self.employee,
                    "time": ["between", [start_datetime, end_datetime]]
                },
                fields=["log_type", "time", "latitude", "longitude","customer","remarks"]
            )

            # Sort by timestamp
            checkins = sorted(checkins, key=lambda x: x.time)

            current_row = None

            for entry in checkins:

                # --- Handle CHECK-IN ---
                if entry.log_type in ("IN", "CHECKIN"):
                    current_row = self.append("employee_site_tracking", {})
                    current_row.checkin_time = entry.time
                    current_row.checkin_lat = entry.latitude
                    current_row.checkin_long = entry.longitude
                    current_row.remarks = entry.remarks
                    current_row.customer = entry.customer

                # --- Handle CHECK-OUT ---
                elif entry.log_type in ("OUT", "CHECKOUT"):
                    if current_row:
                        current_row.checkout_time = entry.time
                        current_row.checkout_lat = entry.latitude
                        current_row.checkout_long = entry.longitude
                        current_row = None  # close the row

            # frappe.msgprint("Site locations updated from Employee Checkin.")

                
                
    
    
    def create_expense_claim(self):
            # Prevent duplicate claims
            if frappe.db.exists(
                "Expense Claim",
                {"reference_name": self.name, "executive_expense_manager": self.name}
            ):
                frappe.throw("Expense Claim already created for this record.")

            if not self.employee:
                frappe.throw("Employee is mandatory to create Expense Claim.")

            expense_claim = frappe.new_doc("Expense Claim")
            expense_claim.employee = self.employee
            expense_claim.posting_date = frappe.utils.nowdate()
            expense_claim.company = frappe.defaults.get_user_default("Company")

          
            
          

            # ---------------- Expenses ----------------
            # 1. Travel expenses first — generated from site tracking
            rate = self.rate_per_km or 0
            for idx, site in enumerate(self.employee_site_tracking, start=1):
                distance = site.actual_distance or 0
                if distance <= 0:
                    continue
                segment_label = format_clean_travel_label(site.customer or site.site or site.location_name, f"Site {idx}")
                expense_claim.append("expenses", {
                    "expense_type": self.travel_expense_type,
                    "expense_date": self.date,
                    "executive_expense_manager": self.name,
                    "amount": distance * rate,
                    "sanctioned_amount": distance * rate,
                    "description": (
                        f"Vehicle Type: {self.vehicle_type}, "
                        f"{segment_label}: {distance} km "
                        f"@ {rate} per km"
                    )
                })

            # End leg
            end_distance = self.actual_end_distance or 0
            if end_distance > 0:
                end_label = format_clean_travel_label(self.end_narration, "End")
                expense_claim.append("expenses", {
                    "expense_type": self.travel_expense_type,
                    "expense_date": self.date,
                    "executive_expense_manager": self.name,
                    "amount": end_distance * rate,
                    "sanctioned_amount": end_distance * rate,
                    "description": (
                        f"Vehicle Type: {self.vehicle_type}, "
                        f"{end_label}: {end_distance} km "
                        f"@ {rate} per km"
                    )
                })

            # 2. Other expenses from child table
            for row in self.employee_expense_tracking:
                if row.amount and row.amount > 0:
                    expense_claim.append("expenses", {
                        "expense_type": row.expense_type,
                        "expense_date": self.date,
                        "executive_expense_manager": self.name,
                        "amount": row.amount,
                        "sanctioned_amount": row.amount,
                        "description": row.description
                    })

            expense_claim.insert(ignore_permissions=True)
            

            frappe.msgprint(
                f"Expense Claim <b>{expense_claim.name}</b> created successfully."
            )
            
    def calculate_odometer_distance(self):
        start_odometer = self.start_odometerkm or 0
        end_odometer = self.end_odometerkm or 0

        if not (start_odometer and end_odometer):
            self.odometer_distance = 0
            return

        self.odometer_distance = round(end_odometer - start_odometer, 3)

  
    def calculate_totals(self):
        # 1. Total distance from Employee Site Tracking
        total_distance = 0
        for row in self.employee_site_tracking:
            total_distance += (row.actual_distance or 0)

        total_distance += (self.actual_end_distance or 0)
        self.total_distance = total_distance

        # 2. Travel expense = total distance × rate_per_km
        rate = self.rate_per_km or 0
        self.total_travel_expense = total_distance * rate

        # 3. Total other expenses from Employee Expense Tracking
        total_other = 0
        for row in self.employee_expense_tracking:
            total_other += (row.amount or 0)

        self.total_other_expenses = total_other

        # 4. Grand total
        self.total_expense = self.total_travel_expense + self.total_other_expenses

    def calculate_site_distances(self):

        
        
            # Starting point for the first row
            prev_lat = self.start_lat
            prev_long = self.start_long

            for row in self.employee_site_tracking:

                # If site location is missing, there is no site distance to calculate.
                if not (row.site_lat and row.site_long):
                    row.distance_travelled = 0
                    
                    continue

                if not (prev_lat and prev_long):
                    row.distance_travelled = 0
                    prev_lat = row.site_lat
                    prev_long = row.site_long
                    continue

                # Calculate distance between previous location and current site.
                distance = street_distance(
                    prev_lat,
                    prev_long,
                    row.site_lat,
                    row.site_long,
                    vehicle_type=self.vehicle_type,
                )

                # Save distance
                row.distance_travelled = round(distance, 3)
                if not row.actual_distance:
                    row.actual_distance = round_actual_distance(distance)

                # Update previous coordinates to current site.
                prev_lat = row.site_lat
                prev_long = row.site_long

            # ---------- Last leg: last site -> end point ----------
            self.end_distance_travelled = 0
            if self.end_lat and self.end_long and self.employee_site_tracking:
                last = next(
                    (
                        row for row in reversed(self.employee_site_tracking)
                        if row.site_lat and row.site_long
                    ),
                    None,
                )
                if last:
                    last_leg = street_distance(
                        last.site_lat,
                        last.site_long,
                        self.end_lat,
                        self.end_long,
                        vehicle_type=self.vehicle_type,
                    )
                    self.end_distance_travelled = round(last_leg, 3)
                    if not self.actual_end_distance:
                        self.actual_end_distance = round_actual_distance(last_leg)




    def fill_location_names(self):
        for row in self.employee_site_tracking:
            if row.site_lat and row.site_long:
                if not row.location_name:
                    row.location_name = reverse_geocode(row.site_lat, row.site_long)
                
                
                    
    @frappe.whitelist()           
    def build_route_polyline(self):
        coords = []
        features = []

        # ---------------- Helper to Add Marker ----------------
        def add_marker(lat, lon, name="", color="blue"):
            if lat and lon:
                features.append({
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [lon, lat]
                    },
                    "properties": {
                        "name": name,
                        "marker-color": color,
                        "marker-size": "medium"
                    }
                })

        def add_distance_label(start_coord, end_coord, distance, color="#2563eb", leg_index=None):
            if not distance:
                return

            start_lon, start_lat = start_coord
            end_lon, end_lat = end_coord
            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [
                        (start_lon + end_lon) / 2,
                        (start_lat + end_lat) / 2,
                    ],
                },
                "properties": {
                    "name": "Distance Label",
                    "distance_label": f"{round(distance, 3)} km",
                    "color": color,
                    "leg_index": leg_index,
                },
            })

        def add_direction_marker(start_coord, end_coord):
            start_lon, start_lat = start_coord
            end_lon, end_lat = end_coord

            dx = end_lon - start_lon
            dy = end_lat - start_lat
            length = math.hypot(dx, dy)
            if not length:
                return

            unit_x = dx / length
            unit_y = dy / length
            perp_x = -unit_y
            perp_y = unit_x

            arrow_lon = start_lon + dx * 0.6
            arrow_lat = start_lat + dy * 0.6
            arrow_size = min(max(length * 0.18, 0.00025), length * 0.45, 0.001)
            arrow_width = arrow_size * 0.6

            base_lon = arrow_lon - unit_x * arrow_size
            base_lat = arrow_lat - unit_y * arrow_size

            left = [
                base_lon + perp_x * arrow_width,
                base_lat + perp_y * arrow_width
            ]
            right = [
                base_lon - perp_x * arrow_width,
                base_lat - perp_y * arrow_width
            ]
            tip = [arrow_lon, arrow_lat]

            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [tip, left, right, tip]
                    ]
                },
                "properties": {
                    "name": "Direction",
                    "stroke": "#0f766e",
                    "stroke-width": 2,
                    "fill": "#0f766e",
                    "fill-opacity": 1
                }
            })

        frappe.log_error(
            title="Build Route Polyline", 
            message="Building route polyline for Executive Expense Manager."
        )

        # ---------------- START POINT ----------------
        if self.start_lat and self.start_long:
            coords.append([self.start_long, self.start_lat])
            add_marker(
                self.start_lat,
                self.start_long,
                "Start Location",
                "#00cc44"     # green
            )

        segment_distances = []

        # ---------------- SITE MARKERS ONLY ----------------

        for idx, row in enumerate(self.employee_site_tracking, start=1):

            if not (row.site_lat and row.site_long):
                continue

            coords.append([row.site_long, row.site_lat])

            # Marker
            site_label = row.customer or row.location_name or ""
            add_marker(
                row.site_lat,
                row.site_long,
                f"Site {idx}: {site_label}",
                "#0066ff"    # blue
            )

            # Store actual segment distance for map labels.
            if row.actual_distance:
                segment_distances.append(row.actual_distance)
            else:
                segment_distances.append(0)

        # ---------------- END POINT ----------------
        if self.end_lat and self.end_long:
            coords.append([self.end_long, self.end_lat])
            add_marker(
                self.end_lat,
                self.end_long,
                "End Location",
                "#ff3333"     # red
            )
            if len(coords) >= 2:
                segment_distances.append(self.actual_end_distance or self.end_distance_travelled or 0)

        # ---------------- LINESTRING ROUTE ----------------
        if len(coords) >= 2:
            leg_palette = [
                "#2563eb",  # Blue
                "#059669",  # Emerald
                "#d97706",  # Amber
                "#7c3aed",  # Violet
                "#db2777",  # Pink
                "#0891b2",  # Cyan
                "#ea580c",  # Orange
                "#4f46e5",  # Indigo
            ]

            waypoints = [(lat, lon) for lon, lat in coords]
            route_legs = get_google_route_legs(waypoints, vehicle_type=self.vehicle_type)
            has_road_legs = bool(route_legs and len(route_legs) == len(coords) - 1)

            for idx, (start_coord, end_coord) in enumerate(zip(coords, coords[1:])):
                leg_color = leg_palette[idx % len(leg_palette)]
                distance = segment_distances[idx] if idx < len(segment_distances) else 0

                if has_road_legs and len(route_legs[idx]) >= 2:
                    leg_coords = route_legs[idx]
                    mid_idx = len(leg_coords) // 2
                    seg_start = leg_coords[max(0, mid_idx - 1)]
                    seg_end = leg_coords[mid_idx]
                else:
                    leg_coords = [start_coord, end_coord]
                    seg_start = start_coord
                    seg_end = end_coord

                features.append({
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": leg_coords
                    },
                    "properties": {
                        "name": "Travel Route",
                        "leg_index": idx + 1,
                        "stroke": leg_color,
                        "stroke-width": 4.5,
                        "distance": distance,
                    }
                })

                add_direction_marker(seg_start, seg_end)
                add_distance_label(seg_start, seg_end, distance, color=leg_color, leg_index=idx + 1)

        # ---------------- FINAL GEOJSON ----------------
        geojson = {
            "type": "FeatureCollection",
            "features": features
        }

        self.employee_route = frappe.as_json(geojson)
        if not self.is_new() and not frappe.flags.in_save and frappe.db.exists(self.doctype, self.name):
            self.db_set("employee_route", self.employee_route, update_modified=False)


@frappe.whitelist()
def get_route_map_config():
    """Return routing provider and Google Maps API key for EEM map rendering."""
    settings = get_routing_settings()
    provider = settings.get("provider") or "OpenRouteService"
    return {
        "routing_provider": provider,
        "google_map_key": settings.get("google_key", "") if provider == "Google Maps" else "",
    }


def get_travel_segment_label(row, idx):
    return row.customer or row.site or row.location_name or f"Site {idx}"


def append_travel_expense_rows(expense_claim, eem):
    rate = eem.rate_per_km or 0

    for idx, row in enumerate(eem.employee_site_tracking, start=1):
        distance = row.actual_distance or 0
        if distance <= 0:
            continue

        amount = distance * rate
        segment_label = get_travel_segment_label(row, idx)
        expense_claim.append("expenses", {
            "expense_type": eem.travel_expense_type,
            "expense_date": eem.date,
            "amount": amount,
            "sanctioned_amount": amount,
            "executive_expense_manager": eem.name,
            "description": (
                f"Vehicle Type: {eem.vehicle_type}, "
                f"Travel to {segment_label}: {distance} km "
                f"@ {rate} per km"
            )
        })

    end_distance = eem.actual_end_distance or 0
    if end_distance > 0:
        amount = end_distance * rate
        end_label = eem.end_narration or "End location"
        expense_claim.append("expenses", {
            "expense_type": eem.travel_expense_type,
            "expense_date": eem.date,
            "amount": amount,
            "sanctioned_amount": amount,
            "executive_expense_manager": eem.name,
            "description": (
                f"Vehicle Type: {eem.vehicle_type}, "
                f"Travel to {end_label}: {end_distance} km "
                f"@ {rate} per km"
            )
        })





@frappe.whitelist()
def bulk_create_expense_claim(executive_expense_managers):

    if isinstance(executive_expense_managers, str):
        executive_expense_managers = frappe.parse_json(executive_expense_managers)

    # Check for any draft EEMs among the selected records — block if found
    draft_eems = frappe.get_all(
        "Executive Expense Manager",
        filters={
            "name": ["in", executive_expense_managers],
            "docstatus": 0,
        },
        fields=["name", "date", "employee"],
        order_by="date asc",
    )

    if draft_eems:
        draft_list = "<br>".join(
            f"&bull; <b>{frappe.utils.formatdate(d.date)}</b> &nbsp;({d.name})"
            for d in draft_eems
        )
        frappe.throw(
            f"Cannot create Expense Claim. The following selected records are still in "
            f"<b>Draft</b> state. Please submit them first before generating the Expense Claim:"
            f"<br><br>{draft_list}",
            title="Draft Records Found"
        )

    eems = frappe.get_all(
        "Executive Expense Manager",
        filters={
            "name": ["in", executive_expense_managers],
            "docstatus": 1,
        },
        fields=["name", "employee", "expense_claim_status"]
    )

    if not eems:
        frappe.throw("No valid submitted records found.")

    # ---- Group EEMs by Employee ----
    employee_map = {}
    for row in eems:
        if row.expense_claim_status not in ("Not Created", "Cancelled"):
            continue
        employee_map.setdefault(row.employee, []).append(row.name)

    if not employee_map:
        frappe.throw("No eligible records to process.")

    created_claims = []

    # ---- One Expense Claim per Employee ----
    for employee, eem_names in employee_map.items():

        expense_claim = frappe.new_doc("Expense Claim")
        expense_claim.employee = employee
        expense_claim.posting_date = frappe.utils.nowdate()
        expense_claim.company = frappe.defaults.get_user_default("Company")

        for eem_name in eem_names:
            eem = frappe.get_doc("Executive Expense Manager", eem_name)

            # ---- Travel Expenses First — generated from site tracking ----
            rate = eem.rate_per_km or 0
            for idx, site in enumerate(eem.employee_site_tracking, start=1):
                distance = site.actual_distance or 0
                if distance <= 0:
                    continue
                segment_label = site.customer or site.site or site.location_name or f"Site {idx}"
                expense_claim.append("expenses", {
                    "expense_type": eem.travel_expense_type,
                    "expense_date": eem.date,
                    "executive_expense_manager": eem.name,
                    "amount": distance * rate,
                    "sanctioned_amount": distance * rate,
                    "description": (
                        f"Vehicle Type: {eem.vehicle_type}, "
                        f"Travel to {segment_label}: {distance} km "
                        f"@ {rate} per km"
                    )
                })

            # End leg
            end_distance = eem.actual_end_distance or 0
            if end_distance > 0:
                end_label = eem.end_narration or "End location"
                expense_claim.append("expenses", {
                    "expense_type": eem.travel_expense_type,
                    "expense_date": eem.date,
                    "executive_expense_manager": eem.name,
                    "amount": end_distance * rate,
                    "sanctioned_amount": end_distance * rate,
                    "description": (
                        f"Vehicle Type: {eem.vehicle_type}, "
                        f"Travel to {end_label}: {end_distance} km "
                        f"@ {rate} per km"
                    )
                })

            # ---- Other Expenses ----
            for row in eem.employee_expense_tracking:
                if row.amount and row.amount > 0:
                    expense_claim.append("expenses", {
                        "expense_type": row.expense_type,
                        "expense_date": eem.date,
                        "amount": row.amount,
                        "sanctioned_amount": row.amount,
                        "executive_expense_manager": eem.name,
                        "description": row.description or ""
                    })

            # Update EEM status
            eem.expense_claim_status = "Processing"
            eem.save(ignore_permissions=True)

        expense_claim.insert(ignore_permissions=True)
        created_claims.append(expense_claim.name)

    return (
        f"Created {len(created_claims)} Expense Claim(s):<br>"
        + "<br>".join(created_claims)
    )


@frappe.whitelist()
def create_employee_expense_claim(employee, start_date, end_date):
    if not employee:
        frappe.throw("Employee is required.")
    if not start_date or not end_date:
        frappe.throw("Start Date and End Date are required.")
    if frappe.utils.getdate(start_date) > frappe.utils.getdate(end_date):
        frappe.throw("Start Date cannot be after End Date.")

    # Check for any draft (docstatus=0) EEMs in the date range — block if found
    draft_eems = frappe.get_all(
        "Executive Expense Manager",
        filters={
            "employee": employee,
            "date": ["between", [start_date, end_date]],
            "docstatus": 0,
        },
        fields=["name", "date"],
        order_by="date asc",
    )

    if draft_eems:
        draft_list = "<br>".join(
            f"&bull; <b>{frappe.utils.formatdate(d.date)}</b> &nbsp;({d.name})"
            for d in draft_eems
        )
        frappe.throw(
            f"Cannot create Expense Claim. The following Executive Expense Manager records "
            f"in this date range are still in <b>Draft</b> state. "
            f"Please submit them first before generating the Expense Claim:<br><br>{draft_list}",
            title="Draft Records Found"
        )

    eems = frappe.get_all(
        "Executive Expense Manager",
        filters={
            "employee": employee,
            "date": ["between", [start_date, end_date]],
            "expense_claim_status": "Not Created",
            "docstatus": 1,
        },
        fields=["name"],
        order_by="date asc, name asc",
    )

    if not eems:
        frappe.throw("No eligible submitted Executive Expense Manager records found for the selected employee and date range. Only submitted records without an existing Expense Claim are included.")

    return bulk_create_expense_claim([row.name for row in eems])


@frappe.whitelist()
def get_eem_employees(doctype, txt, searchfield, start, page_length, filters):
    """Return list of employees who have Executive Expense Manager records with employee name"""
    employees = frappe.get_all(
        "Executive Expense Manager",
        fields=["DISTINCT employee"],
        filters={"employee": ["like", f"%{txt}%"]} if txt else {},
        limit_page_length=page_length,
        limit_start=start,
    )
    
    result = []
    for emp in employees:
        emp_doc = frappe.get_doc("Employee", emp.employee)
        result.append([emp.employee, f"{emp.employee} - {emp_doc.employee_name}"])
    
    return result


# ----------------------------
# Status Handling  Functions
# ----------------------------

def get_eem_names_from_expense_claim(doc):
    """Collect unique Executive Expense Manager names from Expense Claim rows"""
    eem_names = set()

    if not doc.expenses:
        return eem_names

    for row in doc.expenses:
        if row.executive_expense_manager:
            eem_names.add(row.executive_expense_manager)

    return eem_names


def get_eem_status_from_expense_claim(doc):
    """Map Expense Claim state to EEM status."""
    if doc.docstatus == 2:
        return "Cancelled"

    if doc.docstatus == 0:
        return "Processing"

    status = doc.status
    if hasattr(doc, "set_status"):
        doc.set_status()
        status = doc.status

    if status == "Paid":
        return "Paid"

    if doc.approval_status == "Rejected" or status == "Rejected":
        return "Rejected"

    if status == "Unpaid":
        return "Unpaid"

    if doc.approval_status == "Approved" or status == "Approved":
        return "Approved"

    return "Submitted"


def update_eem_status(doc, status=None):
    """Update linked EEM status safely without triggering unnecessary hooks."""
    eem_names = get_eem_names_from_expense_claim(doc)

    if not eem_names:
        return

    status = status or get_eem_status_from_expense_claim(doc)

    for eem_name in eem_names:
        if not frappe.db.exists("Executive Expense Manager", eem_name):
            continue

        values = {
            "expense_claim_status": status
        }

        # Store Expense Claim reference if field exists
        if frappe.db.has_column("Executive Expense Manager", "expense_claim"):
            values["expense_claim"] = doc.name

        frappe.db.set_value(
            "Executive Expense Manager",
            eem_name,
            values,
            update_modified=False
        )


# ----------------------------
# Hook Handlers
# ----------------------------

def update_eem_on_draft_save(doc, method=None):
    """
    Triggered on after_save.
    Draft Expense Claims keep linked EEMs in Processing.
    """
    if doc.docstatus != 0:
        return

    update_eem_status(doc)


def update_eem_on_submit(doc, method=None):
    """
    Triggered on on_submit.
    """
    update_eem_status(doc)


def update_eem_on_update(doc, method=None):
    """
    Triggered on on_update.
    Keep EEM status aligned with Expense Claim status.
    """
    update_eem_status(doc)


def update_eem_on_cancel(doc, method=None):
    """
    Triggered on on_cancel.
    """
    update_eem_status(doc, "Not Created")


def update_eem_on_draft_delete(doc, method=None):
    """
    Triggered when a draft Expense Claim is deleted.
    Revert linked EEMs to their initial claim state.
    """
    if doc.docstatus != 0:
        return

    update_eem_status(doc, "Not Created")
    

def update_eem_on_payment_submit(doc, method=None):
    """
    Triggered on Payment Entry submit.
    Update linked EEMs from linked Expense Claim status.
    """
    if doc.docstatus != 1:
        return

    if not doc.references:
        return

    linked_expense_claims = [
        ref.reference_name for ref in doc.references
        if ref.reference_doctype == "Expense Claim"
    ]

    for expense_claim_name in linked_expense_claims:
        expense_claim = frappe.get_doc("Expense Claim", expense_claim_name)
        update_eem_status(expense_claim)
        

def update_eem_on_payment_cancel(doc, method=None):
    """
    Triggered on Payment Entry cancel.
    Revert linked EEMs from the linked Expense Claim status.
    """
    if doc.docstatus != 2:
        return

    if not doc.references:
        return

    linked_expense_claims = [
        ref.reference_name for ref in doc.references
        if ref.reference_doctype == "Expense Claim"
    ]

    for expense_claim_name in linked_expense_claims:
        expense_claim = frappe.get_doc("Expense Claim", expense_claim_name)
        update_eem_status(expense_claim)
