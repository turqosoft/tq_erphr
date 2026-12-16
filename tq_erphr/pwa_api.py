import frappe
from frappe import _
from frappe.boot import load_translations
from frappe.query_builder.functions import Coalesce, Count, Sum, Avg, IfNull


@frappe.whitelist()
def get_current_user_info() -> dict:
	current_user = frappe.session.user
	user = frappe.db.get_value(
		"User", current_user, ["name", "first_name", "full_name", "user_image"], as_dict=True
	)
	if user:
		user["roles"] = frappe.get_roles(current_user)
	return user or {}


@frappe.whitelist(methods=["POST"])
def change_user_password(old_password: str, new_password: str) -> dict:
	"""
	Change the password for the current authenticated user.
	Verifies old password, updates to new password, and invalidates all other active sessions.
	"""
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Please log in to change your password."), frappe.PermissionError)

	if not old_password or not new_password:
		frappe.throw(_("Current password and new password are required."))

	if len(new_password) < 6:
		frappe.throw(_("New password must be at least 6 characters long."))

	if old_password == new_password:
		frappe.throw(_("New password cannot be the same as your current password."))

	try:
		from frappe.core.doctype.user.user import check_password, _update_password
		check_password(current_user, old_password)
	except frappe.AuthenticationError:
		frappe.throw(_("Current password is incorrect."))
	except Exception as e:
		frappe.throw(_("Authentication failed: {0}").format(str(e)))

	from frappe.core.doctype.user.user import _update_password
	from frappe.sessions import clear_sessions

	_update_password(current_user, new_password, logout_all_sessions=True)
	clear_sessions(user=current_user, keep_current=True, force=True)

	return {
		"status": "success",
		"message": _("Password changed successfully. All other devices have been logged out.")
	}


@frappe.whitelist()
def get_current_employee_info() -> dict:
    current_user = frappe.session.user
    if not current_user or current_user == "Guest":
        return None
 
    employee = frappe.db.get_value(
        "Employee",
        {"user_id": current_user, "status": "Active"},
        [
            "name",
            "first_name",
            "last_name",
            "employee_name",
            "designation",
            "department",
            "company",
            "reports_to",
            "user_id",
            "image",
            "date_of_joining",
            "cell_number",
            "company_email",
            "personal_email",
        ],
        as_dict=True,
    )
    if not employee:
        return None
 
    # User is considered a Sales Person ONLY if their Employee ID or Name is linked to an enabled record in the Sales Person DocType
    sales_person = frappe.db.get_value(
        "Sales Person",
        {"employee": employee["name"], "enabled": 1},
        ["name", "sales_person_name"],
        as_dict=True,
    )
    if not sales_person and employee.get("employee_name"):
        sales_person = frappe.db.get_value(
            "Sales Person",
            {"sales_person_name": employee["employee_name"], "enabled": 1},
            ["name", "sales_person_name"],
            as_dict=True,
        )
 
    employee["is_sales_person"] = bool(sales_person)
    employee["sales_person_name"] = sales_person["name"] if sales_person else None
 
    # Fetch Company Name and Logo
    company_name = employee.get("company") or frappe.defaults.get_global_default("company")
    company_doc = None
    if company_name:
        company_doc = frappe.db.get_value(
            "Company",
            company_name,
            ["name", "company_name", "company_logo"],
            as_dict=True,
        )
 
    employee["company_name"] = (company_doc.get("company_name") if company_doc else company_name) or "Total Quality"
    employee["company_logo"] = company_doc.get("company_logo") if company_doc else None
    if not employee.get("company") and company_name:
        employee["company"] = company_name
 
    website_app_logo = frappe.db.get_single_value("Website Settings", "app_logo") if frappe.db.exists("DocType", "Website Settings") else None
    employee["app_logo"] = employee["company_logo"] or website_app_logo
 
    view_all_pref = frappe.defaults.get_user_default("mobibiz_view_all_customers", current_user)
    employee["view_all_customers"] = bool(view_all_pref and str(view_all_pref).lower() in ("1", "true", "yes"))
 
    # Check Supervisor status & Subordinates count
    subordinates = get_subordinate_sales_persons(current_user)
    employee["is_supervisor"] = bool(subordinates)
    employee["subordinates_count"] = len(subordinates)
 
    # CRM Support role
    from tq_erphr.pwa_crm_api import get_user_service_team
    svc = get_user_service_team()
    employee["is_service_engineer"] = svc["is_service_engineer"]
    employee["is_service_supervisor"] = svc["is_service_supervisor"]
    employee["service_team"] = svc["team"]
 
    modes = []
    if svc["is_service_engineer"]:
        modes.append("support")
    if employee["is_sales_person"]:
        modes.append("sales")
    employee["available_modes"] = modes or ["sales"]
    employee["default_mode"] = employee["available_modes"][0]  # support first if both
 
    return employee


@frappe.whitelist(methods=["POST"])
def update_user_customer_view_preference(view_all: bool = False) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.PermissionError)

	val = "1" if (view_all is True or str(view_all).lower() in ("1", "true", "yes")) else "0"
	frappe.defaults.set_user_default("mobibiz_view_all_customers", val, current_user)
	return {"status": "success", "view_all_customers": val == "1"}


@frappe.whitelist(methods=["POST"], allow_guest=True)
def get_context_for_dev():
	if not frappe.conf.developer_mode:
		frappe.throw(_("This method is only meant for developer mode"))
	return get_boot()


def get_boot():
	bootinfo = frappe._dict(
		{
			"site_name": frappe.local.site,
			"push_relay_server_url": frappe.conf.get("push_relay_server_url") or "",
			"default_route": "/mobibiz",
		}
	)

	bootinfo.lang = frappe.local.lang
	load_translations(bootinfo)

	return bootinfo


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
	"""Return straight-line distance in meters between two GPS coordinates."""
	import math
	r = 6371000.0
	d_lat = math.radians(lat2 - lat1)
	d_lon = math.radians(lon2 - lon1)
	a = (
		math.sin(d_lat / 2) ** 2
		+ math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
	)
	c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
	return r * c


def _validate_employee_geofence(lat: float, lon: float) -> None:
	"""Strictly block check-in/out when employee has enabled geofences and is outside all of them."""
	from tq_erphr.mobile_api import get_employee_geofencing

	geo = get_employee_geofencing()
	if not geo.get("has_geofencing"):
		return

	enabled_fences = geo.get("enabled_geofences") or []
	if not enabled_fences:
		return

	closest_dist = None
	closest_radius = None
	for fence in enabled_fences:
		f_lat = float(fence.get("latitude") or 0.0)
		f_lon = float(fence.get("longitude") or 0.0)
		f_radius = int(fence.get("radius_meters") or fence.get("radius") or 0)
		if f_radius <= 0 or (f_lat == 0.0 and f_lon == 0.0):
			continue
		dist = _haversine_meters(lat, lon, f_lat, f_lon)
		if dist <= f_radius:
			return
		if closest_dist is None or dist < closest_dist:
			closest_dist = dist
			closest_radius = f_radius

	if closest_dist is not None:
		frappe.throw(
			_("Outside allowed geofence area ({0} m away, allowed radius {1} m). Check-in / Check-out is strictly blocked outside the geofence.").format(
				int(round(closest_dist)),
				int(closest_radius),
			)
		)


@frappe.whitelist()
def get_employee_checkin_status() -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return {}

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		return {"employee": None}

	today = frappe.utils.today()
	checkins = frappe.get_all(
		"Employee Checkin",
		filters={"employee": employee},
		fields=["name", "employee", "employee_name", "log_type", "time", "latitude", "longitude", "device_id"],
		order_by="time desc",
		limit=20,
	)

	last_checkin = checkins[0] if checkins else None
	next_action = "OUT" if (last_checkin and last_checkin.log_type == "IN") else "IN"

	today_checkins = []
	for c in checkins:
		if not c.time:
			continue
		t_str = str(c.time)
		if t_str.startswith(str(today)):
			today_checkins.append(c)

	from tq_erphr.mobile_api import _face_recognition_checkin_enabled, get_employee_geofencing

	face_enabled = bool(_face_recognition_checkin_enabled())
	face_enrolled = bool(
		frappe.db.exists(
			"Employee Face Profile",
			{"employee": employee, "is_active": 1, "enrollment_status": "Enrolled"},
		)
	)
	geofencing = get_employee_geofencing()

	return {
		"employee": employee,
		"last_checkin": last_checkin,
		"next_action": next_action,
		"today_checkins": today_checkins,
		"face_recognition_enabled": face_enabled,
		"face_enrolled": face_enrolled,
		"geofencing": geofencing,
	}


@frappe.whitelist()
def add_employee_checkin(
	log_type: str = "IN",
	latitude=None,
	longitude=None,
	device_id: str = None,
	remarks: str = None,
	selfie_base64: str = None,
) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	if log_type not in ("IN", "OUT"):
		log_type = "IN"

	lat = 0.0
	lon = 0.0
	try:
		if latitude is not None and str(latitude).strip() != "":
			lat = float(latitude)
	except (ValueError, TypeError):
		lat = 0.0

	try:
		if longitude is not None and str(longitude).strip() != "":
			lon = float(longitude)
	except (ValueError, TypeError):
		lon = 0.0

	if not lat or not lon or (lat == 0.0 and lon == 0.0):
		frappe.throw(_("GPS Location is mandatory for attendance check-in / check-out. Please enable location on your device."))

	# Strictly enforce geofencing for both IN and OUT
	_validate_employee_geofence(lat, lon)

	# Enforce face recognition if enabled in HR Settings
	from tq_erphr.mobile_api import (
		_face_recognition_checkin_enabled,
		_get_selfie_image,
		verify_face_for_employee,
	)

	image = None
	if _face_recognition_checkin_enabled():
		if not frappe.db.exists(
			"Employee Face Profile",
			{"employee": employee, "is_active": 1, "enrollment_status": "Enrolled"},
		):
			frappe.throw(
				_("Your face is not enrolled yet. Please contact HR / Admin to enroll your face before checking in or out.")
			)

		image, _resolved_url, _image_bytes = _get_selfie_image(image_base64=selfie_base64)
		face_result = verify_face_for_employee(employee, image)
		if not face_result.get("matched"):
			frappe.throw(
				_("Face verification failed: {0}").format(
					face_result.get("message") or face_result.get("status")
				)
			)

	# If no device_id was passed, infer from HTTP request user agent
	if not device_id:
		user_agent = frappe.request.headers.get("User-Agent", "Unknown Device") if hasattr(frappe, "request") and frappe.request else "Mobile PWA"
		device_id = user_agent[:140]

	checkin_data = {
		"doctype": "Employee Checkin",
		"employee": employee,
		"log_type": log_type,
		"time": frappe.utils.now_datetime(),
		"device_id": (device_id or "Mobile PWA")[:140],
		"latitude": lat,
		"longitude": lon,
	}

	doc = frappe.get_doc(checkin_data)
	if remarks and hasattr(doc, "remarks"):
		doc.remarks = str(remarks)[:250]

	doc.insert(ignore_permissions=True)

	if image is not None:
		import cv2
		from frappe.utils.file_manager import save_file

		success, encoded_selfie = cv2.imencode(
			".jpg",
			image,
			[cv2.IMWRITE_JPEG_QUALITY, 90],
		)
		if not success:
			frappe.throw(_("Could not prepare the selfie attachment"))

		selfie_file = save_file(
			fname=f"checkin-selfie-{doc.name}.jpg",
			content=encoded_selfie.tobytes(),
			dt="Employee Checkin",
			dn=doc.name,
			is_private=1,
			df="face_selfie",
		)
		doc.db_set("face_selfie", selfie_file.file_url)
		doc.face_selfie = selfie_file.file_url

	return doc.as_dict()


@frappe.whitelist()
def get_employee_checkin_history(limit: int = 10, limit_start: int = 0) -> list:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return []

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		return []

	try:
		limit = int(limit)
		limit_start = int(limit_start)
	except (ValueError, TypeError):
		limit = 10
		limit_start = 0

	return frappe.get_all(
		"Employee Checkin",
		filters={"employee": employee},
		fields=["name", "employee", "employee_name", "log_type", "time", "latitude", "longitude", "device_id"],
		order_by="time desc",
		limit=limit,
		limit_start=limit_start,
	)


def get_or_create_today_eem_doc(employee: str, date=None):
	if not date:
		date = frappe.utils.today()

	eem_name = frappe.db.get_value(
		"Executive Expense Manager",
		{"employee": employee, "date": date, "docstatus": ["!=", 2]},
		"name",
		order_by="creation desc",
	)
	if eem_name:
		doc = frappe.get_doc("Executive Expense Manager", eem_name)
		if doc.docstatus != 2:
			return doc

	rate_info = get_employee_travel_rates(employee)
	travel_expense_type = rate_info["travel_expense_type"]
	rate_per_km = rate_info["rates"]["Two Wheeler"]

	doc = frappe.get_doc(
		{
			"doctype": "Executive Expense Manager",
			"employee": employee,
			"date": date,
			"vehicle_type": "Two Wheeler",
			"rate_per_km": rate_per_km,
			"travel_expense_type": travel_expense_type,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def get_employee_travel_rates(employee: str) -> dict:
	rates = {"Two Wheeler": 0.0, "Four Wheeler": 0.0, "Other": 0.0}
	travel_expense_type = None

	# 1. Check Sales Person
	sp_name = None
	if employee:
		sp_name = frappe.db.get_value("Sales Person", {"employee": employee, "enabled": 1}, "name")
		if not sp_name:
			emp_name = frappe.db.get_value("Employee", employee, "employee_name")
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
			if sp_data.get("two_wheeler_rate_per_km"):
				rates["Two Wheeler"] = float(sp_data.two_wheeler_rate_per_km)
			if sp_data.get("four_wheeler_rate_per_km"):
				rates["Four Wheeler"] = float(sp_data.four_wheeler_rate_per_km)
			if sp_data.get("other_rate_per_km"):
				rates["Other"] = float(sp_data.other_rate_per_km)
			if sp_data.get("travel_expense_type"):
				travel_expense_type = sp_data.travel_expense_type

	# 2. Check Designation
	designation = frappe.db.get_value("Employee", employee, "designation") if employee else None
	if designation:
		desig_data = frappe.db.get_value(
			"Designation",
			designation,
			["two_wheeler_rate_per_km", "four_wheeler_rate_per_km", "other_rate_per_km", "travel_expense_type"],
			as_dict=True
		)
		if desig_data:
			if not rates["Two Wheeler"] and desig_data.get("two_wheeler_rate_per_km"):
				rates["Two Wheeler"] = float(desig_data.two_wheeler_rate_per_km)
			if not rates["Four Wheeler"] and desig_data.get("four_wheeler_rate_per_km"):
				rates["Four Wheeler"] = float(desig_data.four_wheeler_rate_per_km)
			if not rates["Other"] and desig_data.get("other_rate_per_km"):
				rates["Other"] = float(desig_data.other_rate_per_km)
			if not travel_expense_type and desig_data.get("travel_expense_type"):
				travel_expense_type = desig_data.travel_expense_type

	# 3. Fallback to TQ ERPHRHR Settings
	if frappe.db.exists("DocType", "TQ ERPHRHR Settings"):
		hr_settings = frappe.get_single("TQ ERPHRHR Settings")
		if not rates["Two Wheeler"] and hr_settings.two_wheeler_rate_per_km:
			rates["Two Wheeler"] = float(hr_settings.two_wheeler_rate_per_km)
		if not rates["Four Wheeler"] and hr_settings.four_wheeler_rate_per_km:
			rates["Four Wheeler"] = float(hr_settings.four_wheeler_rate_per_km)
		if not rates["Other"] and hr_settings.other_rate_per_km:
			rates["Other"] = float(hr_settings.other_rate_per_km)
		if not travel_expense_type and hr_settings.travel_expense_type:
			travel_expense_type = hr_settings.travel_expense_type

	# Default fallbacks
	if not rates["Two Wheeler"]:
		rates["Two Wheeler"] = 4.0
	if not rates["Four Wheeler"]:
		rates["Four Wheeler"] = 8.0
	if not rates["Other"]:
		rates["Other"] = 5.0
	if not travel_expense_type:
		travel_expense_type = "Travel"

	return {
		"rates": rates,
		"travel_expense_type": travel_expense_type
	}


def _get_unended_previous_trip(employee: str, today_date: str):
	"""Return the most recent started-but-unended EEM from before today_date, or None."""
	drafts = frappe.get_all(
		"Executive Expense Manager",
		filters={
			"employee": employee,
			"date": ["<", today_date],
			"docstatus": 0,
		},
		fields=["name", "date", "start_time", "end_time", "start_lat", "start_long", "start_odometerkm"],
		order_by="date desc, creation desc",
		limit=10,
	)
	for d in drafts:
		has_visits = frappe.db.exists("Employee Site Tracking", {"parent": d.name, "parenttype": "Executive Expense Manager"})
		if d.start_time or (d.start_lat and d.start_long) or (d.start_odometerkm or 0) > 0 or has_visits:
			return {
				"name": d.name,
				"date": str(d.date),
				"formatted_date": frappe.utils.formatdate(d.date, "dd-mm-yyyy"),
			}
	return None


@frappe.whitelist()
def get_today_eem() -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return {}

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		return {"employee": None}

	checkin_status = get_employee_checkin_status()
	is_checked_in = bool(checkin_status.get("next_action") == "OUT")

	today_date = frappe.utils.today()
	eem_name = frappe.db.get_value(
		"Executive Expense Manager",
		{"employee": employee, "date": today_date, "docstatus": ["!=", 2]},
		"name",
		order_by="creation desc",
	)

	rate_info = get_employee_travel_rates(employee)
	rates = rate_info["rates"]
	enable_actual_distance = bool(frappe.db.get_single_value("TQ ERPHRHR Settings", "enable_actual_distance"))
	allow_start_with_unended_trip = bool(frappe.db.get_single_value("TQ ERPHRHR Settings", "allow_start_with_unended_trip"))
	mandatory_expense_to_end_trip = bool(frappe.db.get_single_value("TQ ERPHRHR Settings", "mandatory_expense_to_end_trip"))
	unended_previous_trip = None if allow_start_with_unended_trip else _get_unended_previous_trip(employee, today_date)

	if not eem_name:
		return {
			"employee": employee,
			"trip_status": "NOT_STARTED",
			"eem": None,
			"doc": None,
			"rates": rates,
			"is_checked_in": is_checked_in,
			"enable_actual_distance": enable_actual_distance,
			"allow_start_with_unended_trip": allow_start_with_unended_trip,
			"mandatory_expense_to_end_trip": mandatory_expense_to_end_trip,
			"unended_previous_trip": unended_previous_trip,
		}

	eem_doc = frappe.get_doc("Executive Expense Manager", eem_name)
	if eem_doc.docstatus == 2:
		return {
			"employee": employee,
			"trip_status": "NOT_STARTED",
			"eem": None,
			"doc": None,
			"rates": rates,
			"is_checked_in": is_checked_in,
			"enable_actual_distance": enable_actual_distance,
			"allow_start_with_unended_trip": allow_start_with_unended_trip,
			"mandatory_expense_to_end_trip": mandatory_expense_to_end_trip,
			"unended_previous_trip": unended_previous_trip,
		}

	# Ensure rates & totals are refreshed
	if not eem_doc.rate_per_km or eem_doc.rate_per_km <= 0:
		eem_doc.add_travel_expensetype_and_rate()

	has_updated_sites = False
	for row in eem_doc.employee_site_tracking:
		if (not row.site_lat or row.site_lat == 0.0) and row.checkin_lat:
			row.site_lat = row.checkin_lat
			has_updated_sites = True
		if (not row.site_long or row.site_long == 0.0) and row.checkin_long:
			row.site_long = row.checkin_long
			has_updated_sites = True

	eem_doc.calculate_odometer_distance()
	eem_doc.calculate_site_distances()
	eem_doc.calculate_totals()

	if has_updated_sites and eem_doc.docstatus == 0:
		eem_doc.save(ignore_permissions=True)
	
	# Determine status
	if eem_doc.docstatus == 1:
		trip_status = "COMPLETED"
	elif eem_doc.start_time or (eem_doc.start_lat and eem_doc.start_long) or eem_doc.start_odometerkm or (eem_doc.employee_site_tracking and len(eem_doc.employee_site_tracking) > 0):
		if eem_doc.end_time and eem_doc.end_odometerkm and eem_doc.end_odometerkm > 0:
			trip_status = "READY_TO_SUBMIT"
		else:
			trip_status = "IN_PROGRESS"
	else:
		trip_status = "NOT_STARTED"

	eem_dict = eem_doc.as_dict()
	return {
		"employee": employee,
		"trip_status": trip_status,
		"eem": eem_dict,
		"doc": eem_dict,
		"rates": rates,
		"is_checked_in": is_checked_in,
		"enable_actual_distance": enable_actual_distance,
		"allow_start_with_unended_trip": allow_start_with_unended_trip,
		"mandatory_expense_to_end_trip": mandatory_expense_to_end_trip,
		"unended_previous_trip": unended_previous_trip,
	}


def validate_sales_person(employee_name: str):
	sp = frappe.db.get_value("Sales Person", {"employee": employee_name, "enabled": 1}, "name")
	if not sp:
		emp_name = frappe.db.get_value("Employee", employee_name, "employee_name")
		if emp_name:
			sp = frappe.db.get_value("Sales Person", {"sales_person_name": emp_name, "enabled": 1}, "name")
	if not sp:
		frappe.throw(_("Access Restricted: Only active Sales Persons mapped in the Sales Person Master can access the Executive Expense Manager."), frappe.PermissionError)
	return sp


@frappe.whitelist()
def start_eem_trip(vehicle_type: str = "Two Wheeler", start_odometerkm: float = 0, start_lat=None, start_long=None, eem_name: str = None) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	validate_sales_person(employee)

	lat = 0.0
	lon = 0.0
	try:
		if start_lat is not None and str(start_lat).strip() != "":
			lat = float(start_lat)
	except (ValueError, TypeError):
		lat = 0.0

	try:
		if start_long is not None and str(start_long).strip() != "":
			lon = float(start_long)
	except (ValueError, TypeError):
		lon = 0.0

	if not lat or not lon or (lat == 0.0 and lon == 0.0):
		frappe.throw(_("GPS Location is mandatory to start your travel day. Please enable location on your device."))

	today_date = frappe.utils.today()
	if eem_name:
		eem_doc = frappe.get_doc("Executive Expense Manager", eem_name)
		if eem_doc.employee != employee:
			frappe.throw(_("You are not authorized to start or update this trip."), frappe.PermissionError)
		if eem_doc.docstatus != 0:
			frappe.throw(_("This trip ({0}) is already submitted or cancelled.").format(eem_name))
	else:
		eem_doc = get_or_create_today_eem_doc(employee, today_date)

	mandatory_expense = bool(frappe.db.get_single_value("TQ ERPHRHR Settings", "mandatory_expense_to_end_trip"))
	if mandatory_expense and not (eem_doc.employee_expense_tracking and len(eem_doc.employee_expense_tracking) > 0):
		frappe.throw(_("Please add at least one expense entry before ending the trip."))

	odo = 0.0
	try:
		if start_odometerkm is not None and str(start_odometerkm).strip() != "":
			odo = float(start_odometerkm)
	except (ValueError, TypeError):
		odo = 0.0

	eem_doc.vehicle_type = vehicle_type or "Two Wheeler"
	eem_doc.start_odometerkm = odo
	eem_doc.start_time = frappe.utils.now_datetime().time()
	eem_doc.start_lat = lat
	eem_doc.start_long = lon
	eem_doc.add_travel_expensetype_and_rate()
	eem_doc.save(ignore_permissions=True)

	return get_today_eem()


@frappe.whitelist()
def add_eem_site_visit(
	customer: str = None,
	site: str = None,
	remarks: str = None,
	latitude=None,
	longitude=None,
	actual_distance: float = 0,
	address: str = None,
	contact_number: str = None,
	category: str = None,
) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	lat = 0.0
	lon = 0.0
	try:
		if latitude is not None and str(latitude).strip() != "":
			lat = float(latitude)
	except (ValueError, TypeError):
		lat = 0.0

	try:
		if longitude is not None and str(longitude).strip() != "":
			lon = float(longitude)
	except (ValueError, TypeError):
		lon = 0.0

	if not lat or not lon or (lat == 0.0 and lon == 0.0):
		frappe.throw(_("GPS Location is mandatory to record a site visit. Please enable location on your device."))

	today_date = frappe.utils.today()
	allow_unended = bool(frappe.db.get_single_value("TQ ERPHRHR Settings", "allow_start_with_unended_trip"))
	if not allow_unended:
		unended = _get_unended_previous_trip(employee, today_date)
		if unended:
			frappe.throw(
				_("Cannot start today's trip. Your previous trip on {0} ({1}) is not ended yet. Please end and submit it first.").format(
					unended["formatted_date"], unended["name"]
				)
			)

	eem_doc = get_or_create_today_eem_doc(employee, today_date)

	dist = 0.0
	try:
		if actual_distance is not None and str(actual_distance).strip() != "":
			dist = float(actual_distance)
	except (ValueError, TypeError):
		dist = 0.0

	now_time = frappe.utils.now_datetime().time()

	eem_doc.append(
		"employee_site_tracking",
		{
			"customer": customer or "",
			"site": site or "",
			"location_name": site or (customer or "Site Location"),
			"checkin_time": now_time,
			"checkin_lat": lat,
			"checkin_long": lon,
			"site_lat": lat,
			"site_long": lon,
			"actual_distance": dist,
			"address": address or "",
			"contact_number": contact_number or "",
			"category": category or "",
			"remarks": remarks or "",
		},
	)

	eem_doc.calculate_site_distances()
	eem_doc.calculate_totals()
	eem_doc.build_route_polyline()
	eem_doc.fill_location_names()
	eem_doc.save(ignore_permissions=True)

	return get_today_eem()


@frappe.whitelist()
def update_eem_site_visit(
	row_name: str,
	customer: str = None,
	site: str = None,
	category: str = None,
	contact_number: str = None,
	address: str = None,
	remarks: str = None,
	actual_distance: float = None,
) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	today_date = frappe.utils.today()
	if eem_name:
		eem_doc = frappe.get_doc("Executive Expense Manager", eem_name)
		if eem_doc.employee != employee:
			frappe.throw(_("You are not authorized to add expenses to this trip."), frappe.PermissionError)
		if eem_doc.docstatus != 0:
			frappe.throw(_("Cannot add expense to a submitted or cancelled trip ({0}).").format(eem_name))
	else:
		eem_doc = get_or_create_today_eem_doc(employee, today_date)

	if eem_doc.docstatus != 0:
		frappe.throw(_("Cannot edit site visit on a submitted or completed travel log."))

	matched_row = None
	for row in eem_doc.employee_site_tracking:
		if row.name == row_name:
			matched_row = row
			break

	if not matched_row:
		frappe.throw(_("Site visit record not found."))

	# Update fields while strictly preserving original GPS coordinates
	if customer is not None:
		matched_row.customer = customer or ""
	if site is not None:
		matched_row.site = site or ""
	if category is not None:
		matched_row.category = category or ""
	if contact_number is not None:
		matched_row.contact_number = contact_number or ""
	if address is not None:
		matched_row.address = address or ""
	if remarks is not None:
		matched_row.remarks = remarks or ""
	if actual_distance is not None and str(actual_distance).strip() != "":
		try:
			matched_row.actual_distance = float(actual_distance)
		except (ValueError, TypeError):
			pass

	matched_row.location_name = matched_row.site or (matched_row.customer or "Site Location")

	eem_doc.calculate_site_distances()
	eem_doc.calculate_totals()
	eem_doc.build_route_polyline()
	eem_doc.fill_location_names()
	eem_doc.save(ignore_permissions=True)

	return get_today_eem()


@frappe.whitelist()
def delete_eem_site_visit(row_name: str) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	today_date = frappe.utils.today()
	if eem_name:
		eem_doc = frappe.get_doc("Executive Expense Manager", eem_name)
		if eem_doc.employee != employee:
			frappe.throw(_("You are not authorized to add expenses to this trip."), frappe.PermissionError)
		if eem_doc.docstatus != 0:
			frappe.throw(_("Cannot add expense to a submitted or cancelled trip ({0}).").format(eem_name))
	else:
		eem_doc = get_or_create_today_eem_doc(employee, today_date)

	if eem_doc.docstatus != 0:
		frappe.throw(_("Cannot delete site visit on a submitted or completed travel log."))

	filtered = [r for r in eem_doc.employee_site_tracking if r.name != row_name]
	eem_doc.set("employee_site_tracking", filtered)
	eem_doc.calculate_site_distances()
	eem_doc.calculate_totals()
	eem_doc.build_route_polyline()
	eem_doc.fill_location_names()
	eem_doc.save(ignore_permissions=True)

	return get_today_eem()


@frappe.whitelist()
def upload_expense_attachment():
	"""
	Uploads a bill/receipt image or PDF from Camera or File Picker
	"""
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	files = frappe.request.files
	if "file" not in files:
		frappe.throw(_("No file uploaded"))

	uploaded_file = files["file"]
	filename = uploaded_file.filename or "receipt.jpg"
	content = uploaded_file.stream.read()

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	dt = None
	dn = None
	if employee:
		eem_name = frappe.db.get_value(
			"Executive Expense Manager",
			{"employee": employee, "date": frappe.utils.today(), "docstatus": ["!=", 2]},
			"name",
		)
		if eem_name:
			dt = "Executive Expense Manager"
			dn = eem_name

	from frappe.utils.file_manager import save_file
	saved_file = save_file(
		fname=filename,
		content=content,
		dt=dt,
		dn=dn,
		folder="Home/Attachments",
		is_private=0,
	)

	return {
		"file_url": saved_file.file_url,
		"file_name": saved_file.file_name,
	}


@frappe.whitelist()
def add_eem_expense(expense_type: str = "Food", amount: float = 0, description: str = None, attachment: str = None, eem_name: str = None) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	today_date = frappe.utils.today()
	if eem_name:
		eem_doc = frappe.get_doc("Executive Expense Manager", eem_name)
		if eem_doc.employee != employee:
			frappe.throw(_("You are not authorized to add expenses to this trip."), frappe.PermissionError)
		if eem_doc.docstatus != 0:
			frappe.throw(_("Cannot add expense to a submitted or cancelled trip ({0}).").format(eem_name))
	else:
		eem_doc = get_or_create_today_eem_doc(employee, today_date)

	amt = 0.0
	try:
		if amount is not None and str(amount).strip() != "":
			amt = float(amount)
	except (ValueError, TypeError):
		amt = 0.0

	if amt <= 0:
		frappe.throw(_("Please enter a valid expense amount greater than 0."))

	eem_doc.append(
		"employee_expense_tracking",
		{
			"expense_type": expense_type or "Others",
			"amount": amt,
			"description": description or "",
			"attachment": attachment or "",
		},
	)

	eem_doc.calculate_totals()
	eem_doc.save(ignore_permissions=True)

	return get_today_eem()


@frappe.whitelist()
def delete_eem_expense(row_name: str) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	today_date = frappe.utils.today()
	if eem_name:
		eem_doc = frappe.get_doc("Executive Expense Manager", eem_name)
		if eem_doc.employee != employee:
			frappe.throw(_("You are not authorized to add expenses to this trip."), frappe.PermissionError)
		if eem_doc.docstatus != 0:
			frappe.throw(_("Cannot add expense to a submitted or cancelled trip ({0}).").format(eem_name))
	else:
		eem_doc = get_or_create_today_eem_doc(employee, today_date)

	if eem_doc.docstatus != 0:
		frappe.throw(_("Cannot delete expense from a submitted or completed travel log."))

	# Filter out the expense row
	filtered_expenses = [row for row in eem_doc.employee_expense_tracking if row.name != row_name]
	eem_doc.set("employee_expense_tracking", filtered_expenses)
	eem_doc.calculate_totals()
	eem_doc.save(ignore_permissions=True)

	return get_today_eem()


@frappe.whitelist()
def end_eem_trip(end_odometerkm: float = 0, end_lat=None, end_long=None, actual_end_distance: float = 0, end_narration: str = None, submit_doc: bool = False, eem_name: str = None) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("No active employee found for current user"))

	lat = 0.0
	lon = 0.0
	try:
		if end_lat is not None and str(end_lat).strip() != "":
			lat = float(end_lat)
	except (ValueError, TypeError):
		lat = 0.0

	try:
		if end_long is not None and str(end_long).strip() != "":
			lon = float(end_long)
	except (ValueError, TypeError):
		lon = 0.0

	if not lat or not lon or (lat == 0.0 and lon == 0.0):
		frappe.throw(_("GPS Location is mandatory to complete your travel day. Please enable location on your device."))

	today_date = frappe.utils.today()
	if eem_name:
		eem_doc = frappe.get_doc("Executive Expense Manager", eem_name)
		if eem_doc.employee != employee:
			frappe.throw(_("You are not authorized to end this trip."), frappe.PermissionError)
		if eem_doc.docstatus != 0:
			frappe.throw(_("This trip ({0}) is already submitted or cancelled.").format(eem_name))
	else:
		eem_doc = get_or_create_today_eem_doc(employee, today_date)

	mandatory_expense = bool(frappe.db.get_single_value("TQ ERPHRHR Settings", "mandatory_expense_to_end_trip"))
	if mandatory_expense and not (eem_doc.employee_expense_tracking and len(eem_doc.employee_expense_tracking) > 0):
		frappe.throw(_("Please add at least one expense entry before ending the trip."))

	odo = 0.0
	try:
		if end_odometerkm is not None and str(end_odometerkm).strip() != "":
			odo = float(end_odometerkm)
	except (ValueError, TypeError):
		odo = 0.0

	dist = 0.0
	try:
		if actual_end_distance is not None and str(actual_end_distance).strip() != "":
			dist = float(actual_end_distance)
	except (ValueError, TypeError):
		dist = 0.0

	eem_doc.end_time = frappe.utils.now_datetime().time()
	eem_doc.end_odometerkm = odo
	eem_doc.end_lat = lat
	eem_doc.end_long = lon
	eem_doc.actual_end_distance = dist
	if end_narration:
		eem_doc.end_narration = str(end_narration)[:200]

	eem_doc.calculate_odometer_distance()
	eem_doc.calculate_site_distances()
	eem_doc.calculate_totals()
	eem_doc.build_route_polyline()
	eem_doc.fill_location_names()

	eem_doc.save(ignore_permissions=True)

	if str(submit_doc).lower() in ("true", "1") and eem_doc.docstatus == 0:
		eem_doc.submit()

	return get_today_eem()


@frappe.whitelist()
def get_eem_history(limit: int = 10, limit_start: int = 0, from_date: str = None, to_date: str = None, vehicle_type: str = None) -> list:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return []

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee and current_user == "Administrator":
		sales_person_emp = frappe.db.get_value("Sales Person", {"enabled": 1}, "employee")
		employee = sales_person_emp or frappe.db.get_value("Employee", {"status": "Active"}, "name")

	if not employee:
		return []

	filters = {"employee": employee, "docstatus": ["!=", 2]}
	if from_date and to_date:
		filters["date"] = ["between", [from_date, to_date]]
	elif from_date:
		filters["date"] = [">=", from_date]
	elif to_date:
		filters["date"] = ["<=", to_date]

	if vehicle_type and vehicle_type not in ("all", "All", ""):
		filters["vehicle_type"] = vehicle_type

	try:
		limit_num = int(limit) if limit else 10
		limit_start_num = int(limit_start) if limit_start else 0
	except (ValueError, TypeError):
		limit_num = 10
		limit_start_num = 0

	history_fields = [
		"name",
		"date",
		"vehicle_type",
		"rate_per_km",
		"start_time",
		"end_time",
		"start_odometerkm",
		"end_odometerkm",
		"remarks",
		"end_narration",
		"total_distance",
		"odometer_distance",
		"total_travel_expense",
		"total_other_expenses",
		"total_expense",
		"expense_claim_status",
		"docstatus",
		"creation",
		"modified",
	]
	if frappe.db.has_column("Executive Expense Manager", "workflow_state"):
		history_fields.append("workflow_state")

	records = frappe.get_all(
		"Executive Expense Manager",
		filters=filters,
		fields=history_fields,
		order_by="date desc, creation desc",
		limit=limit_num,
		limit_start=limit_start_num,
	)

	eem_names = [r.name for r in records]
	if eem_names:
		site_rows = frappe.get_all(
			"Employee Site Tracking",
			filters={"parent": ["in", eem_names]},
			fields=["parent", "customer", "site", "remarks"],
		)
		site_counts = {}
		site_keywords_map = {}
		for row in site_rows:
			parent = row.parent
			site_counts[parent] = site_counts.get(parent, 0) + 1
			kw = f"{row.customer or ''} {row.site or ''} {row.remarks or ''}".strip()
			if kw:
				if parent in site_keywords_map:
					site_keywords_map[parent] += f" {kw}"
				else:
					site_keywords_map[parent] = kw

		expense_rows = frappe.get_all(
			"Employee Expense Tracking",
			filters={"parent": ["in", eem_names]},
			fields=["parent", "name"],
		)
		expense_counts = {}
		for row in expense_rows:
			parent = row.parent
			expense_counts[parent] = expense_counts.get(parent, 0) + 1

		for r in records:
			r["sites_count"] = site_counts.get(r.name, 0)
			r["expenses_count"] = expense_counts.get(r.name, 0)
			r["site_keywords"] = site_keywords_map.get(r.name, "")
	else:
		for r in records:
			r["sites_count"] = 0
			r["expenses_count"] = 0
			r["site_keywords"] = ""

	return records


@frappe.whitelist()
def get_eem_detail(eem_name: str) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, "name")
	if not employee and current_user == "Administrator":
		sales_person_emp = frappe.db.get_value("Sales Person", {"enabled": 1}, "employee")
		employee = sales_person_emp or frappe.db.get_value("Employee", {"status": "Active"}, "name")

	if not employee:
		frappe.throw(_("No active employee profile linked to your account."))

	if not eem_name or not frappe.db.exists("Executive Expense Manager", eem_name):
		frappe.throw(_("Executive Expense Manager record not found."))

	doc = frappe.get_doc("Executive Expense Manager", eem_name)
	if doc.employee != employee and not frappe.has_permission("Executive Expense Manager", "read", doc) and current_user != "Administrator":
		frappe.throw(_("You do not have permission to view this record."), frappe.PermissionError)

	# Check for linked Expense Claim (if any)
	claim_info = None
	linked_claim = frappe.db.get_value(
		"Expense Claim Detail",
		{"executive_expense_manager": doc.name},
		"parent"
	)
	if linked_claim:
		claim_info = frappe.db.get_value(
			"Expense Claim",
			linked_claim,
			["name", "status", "approval_status", "total_claimed_amount", "total_sanctioned_amount", "posting_date"],
			as_dict=True
		)

	return {
		"doc": doc.as_dict(),
		"linked_expense_claim": claim_info,
	}


@frappe.whitelist()
def get_expense_claim_types() -> list:
	return frappe.get_all("Expense Claim Type", fields=["name"], order_by="name asc")


@frappe.whitelist()
def get_customers_list(
	search_term: str = None,
	limit: int = 20,
	limit_start: int = 0,
	latitude: float = None,
	longitude: float = None,
	customer_group: str = None,
	territory: str = None,
) -> list:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return []

	try:
		limit = min(int(limit), 100) if limit else 20
		limit_start = int(limit_start) if limit_start else 0
	except (ValueError, TypeError):
		limit = 20
		limit_start = 0

	user_lat = None
	user_lng = None
	if latitude is not None and longitude is not None:
		try:
			user_lat = float(latitude)
			user_lng = float(longitude)
			if not (-90 <= user_lat <= 90 and -180 <= user_lng <= 180 and not (user_lat == 0 and user_lng == 0)):
				user_lat = None
				user_lng = None
		except (ValueError, TypeError):
			user_lat = None
			user_lng = None

	view_all_pref = frappe.defaults.get_user_default("mobibiz_view_all_customers", current_user)
	can_view_all = bool(view_all_pref and str(view_all_pref).lower() in ("1", "true", "yes"))

	filters = {"disabled": 0}

	if not can_view_all:
		employee = frappe.db.get_value("Employee", {"user_id": current_user, "status": "Active"}, ["name", "employee_name"], as_dict=True)
		sales_person = None
		if employee:
			sales_person = frappe.db.get_value("Sales Person", {"employee": employee["name"], "enabled": 1}, "name")
			if not sales_person and employee.get("employee_name"):
				sales_person = frappe.db.get_value("Sales Person", {"sales_person_name": employee["employee_name"], "enabled": 1}, "name")

		if sales_person:
			sp_row = frappe.db.get_value("Sales Person", sales_person, ["lft", "rgt"], as_dict=True)
			if sp_row and sp_row.lft and sp_row.rgt:
				sales_persons = frappe.get_all(
					"Sales Person",
					filters={"lft": (">=", sp_row.lft), "rgt": ("<=", sp_row.rgt), "enabled": 1},
					pluck="name",
				)
			else:
				sales_persons = [sales_person]

			if sales_persons:
				allowed_customer_names = frappe.get_all(
					"Sales Team",
					filters={
						"parenttype": "Customer",
						"parentfield": "sales_team",
						"sales_person": ["in", sales_persons],
					},
					pluck="parent",
				)
				if allowed_customer_names:
					filters["name"] = ["in", allowed_customer_names]
				else:
					filters["name"] = ["in", ["__NON_EXISTENT__"]]

	if customer_group and customer_group not in ("all", "All", ""):
		filters["customer_group"] = customer_group

	if territory and territory not in ("all", "All", ""):
		filters["territory"] = territory

	or_filters = None
	if search_term and search_term.strip():
		st = f"%{search_term.strip()}%"
		or_filters = [
			["customer_name", "like", st],
			["name", "like", st],
			["territory", "like", st],
			["customer_group", "like", st],
			["mobile_no", "like", st],
		]

	has_lat_col = bool(frappe.db.has_column("Customer", "latitude"))
	has_lng_col = bool(frappe.db.has_column("Customer", "longitude"))

	fields = [
		"name",
		"customer_name",
		"customer_group",
		"territory",
		"mobile_no",
		"email_id",
	]
	if has_lat_col:
		fields.append("latitude")
	if has_lng_col:
		fields.append("longitude")

	import math

	def haversine_km(lat1, lon1, lat2, lon2):
		if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
			return None
		try:
			lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
			if (lat1 == 0 and lon1 == 0) or (lat2 == 0 and lon2 == 0):
				return None
			r = 6371.0
			dlat = math.radians(lat2 - lat1)
			dlon = math.radians(lon2 - lon1)
			a = math.sin(dlat / 2.0) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2.0) ** 2
			c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
			return round(r * c, 2)
		except Exception:
			return None

	if user_lat is not None and user_lng is not None and has_lat_col and has_lng_col:
		all_customers = frappe.get_all(
			"Customer",
			filters=filters,
			or_filters=or_filters,
			fields=fields,
		)
		for c in all_customers:
			c["distance_km"] = haversine_km(user_lat, user_lng, c.get("latitude"), c.get("longitude"))

		def sort_key(c):
			has_coords = 0 if (c.get("latitude") and c.get("longitude") and float(c.get("latitude") or 0) != 0 and float(c.get("longitude") or 0) != 0) else 1
			dist = c.get("distance_km") if c.get("distance_km") is not None else 999999.0
			return (has_coords, dist, c.get("customer_name") or "")

		all_customers.sort(key=sort_key)
		customers = all_customers[limit_start : limit_start + limit]
	else:
		customers = frappe.get_all(
			"Customer",
			filters=filters,
			or_filters=or_filters,
			fields=fields,
			order_by="customer_name asc",
			limit_start=limit_start,
			limit_page_length=limit,
		)
		for c in customers:
			c["distance_km"] = None

	customer_names = [c["name"] for c in customers]
	if customer_names:
		sales_teams = frappe.get_all(
			"Sales Team",
			filters={"parent": ["in", customer_names], "parenttype": "Customer", "parentfield": "sales_team"},
			fields=["parent", "sales_person"],
		)
		sp_map = {}
		for st_row in sales_teams:
			sp_map.setdefault(st_row.parent, []).append(st_row.sales_person)

		inv = frappe.qb.DocType("Sales Invoice")
		inv_q = (
			frappe.qb.from_(inv)
			.select(
				inv.customer,
				Coalesce(Sum(inv.grand_total), 0).as_("total_billed"),
				Coalesce(Sum(inv.outstanding_amount), 0).as_("total_unpaid"),
			)
			.where((inv.docstatus == 1) & (inv.customer.isin(customer_names)))
			.groupby(inv.customer)
		)
		invoice_stats = inv_q.run(as_dict=True)
		stats_map = {row.customer: row for row in invoice_stats}

		for c in customers:
			c["sales_person_names"] = ", ".join(sp_map.get(c["name"], []))
			if "latitude" not in c:
				c["latitude"] = None
			if "longitude" not in c:
				c["longitude"] = None
			st = stats_map.get(c["name"])
			c["total_billed"] = float(st.get("total_billed") or 0.0) if st else 0.0
			c["total_unpaid"] = float(st.get("total_unpaid") or 0.0) if st else 0.0
	else:
		for c in customers:
			c["total_billed"] = 0.0
			c["total_unpaid"] = 0.0
			c["sales_person_names"] = ""

	return customers


@frappe.whitelist()
def get_customer_detail(customer_name: str) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return {}

	if not customer_name:
		return {}

	customer_fields = [
		"name", "customer_name", "customer_group", "territory", "mobile_no", "email_id",
		"customer_primary_contact", "customer_primary_address", "disabled", "creation"
	]
	if frappe.db.has_column("Customer", "latitude"):
		customer_fields.append("latitude")
	if frappe.db.has_column("Customer", "longitude"):
		customer_fields.append("longitude")

	customer = frappe.db.get_value(
		"Customer",
		customer_name,
		customer_fields,
		as_dict=True,
	)
	if not customer:
		return {}

	if "latitude" not in customer:
		customer["latitude"] = None
	if "longitude" not in customer:
		customer["longitude"] = None

	# Sales Team
	sales_team = frappe.get_all(
		"Sales Team",
		filters={"parent": customer_name, "parenttype": "Customer", "parentfield": "sales_team"},
		fields=["sales_person", "allocated_percentage", "contact_no"],
		order_by="idx asc",
	)
	customer["sales_team"] = sales_team

	# Primary Address Text
	customer["address_text"] = ""
	if customer.get("customer_primary_address"):
		try:
			addr = frappe.db.get_value(
				"Address",
				customer["customer_primary_address"],
				["address_line1", "address_line2", "city", "state", "pincode", "address_title"],
				as_dict=True,
			)
			if addr:
				parts = [addr.get(k) for k in ["address_line1", "address_line2", "city", "state", "pincode"] if addr.get(k)]
				customer["address_text"] = ", ".join(parts)
		except Exception:
			customer["address_text"] = ""

	# Billing & Unpaid stats
	inv = frappe.qb.DocType("Sales Invoice")
	inv_q = (
		frappe.qb.from_(inv)
		.select(
			Coalesce(Sum(inv.grand_total), 0).as_("total_billed"),
			Coalesce(Sum(inv.outstanding_amount), 0).as_("total_unpaid"),
		)
		.where((inv.docstatus == 1) & (inv.customer == customer_name))
	)
	inv_stats = inv_q.run(as_dict=True)
	if inv_stats and inv_stats[0].get("total_billed") is not None:
		customer["total_billed"] = float(inv_stats[0].get("total_billed") or 0.0)
		customer["total_unpaid"] = float(inv_stats[0].get("total_unpaid") or 0.0)
	else:
		customer["total_billed"] = 0.0
		customer["total_unpaid"] = 0.0

	try:
		from erpnext.accounts.party import get_dashboard_info
		customer["dashboard_info"] = get_dashboard_info("Customer", customer_name)
	except Exception:
		customer["dashboard_info"] = None

	# Recent Site Visits for this customer from Executive Expense Manager
	st_doctype = frappe.qb.DocType("Employee Site Tracking")
	eem_doctype = frappe.qb.DocType("Executive Expense Manager")
	recent_visits_query = (
		frappe.qb.from_(st_doctype)
		.inner_join(eem_doctype)
		.on(eem_doctype.name == st_doctype.parent)
		.select(
			st_doctype.name,
			st_doctype.parent.as_("eem_name"),
			st_doctype.site,
			st_doctype.checkin_time.as_("visit_time"),
			st_doctype.remarks,
			st_doctype.site_lat.as_("latitude"),
			st_doctype.site_long.as_("longitude"),
			st_doctype.address,
			st_doctype.contact_number,
			st_doctype.category,
			eem_doctype.date.as_("trip_date"),
			eem_doctype.employee_name,
		)
		.where((st_doctype.customer == customer_name) & (eem_doctype.docstatus != 2))
		.orderby(eem_doctype.date, order=frappe.qb.desc)
		.orderby(st_doctype.checkin_time, order=frappe.qb.desc)
		.limit(10)
	)
	customer["recent_visits"] = recent_visits_query.run(as_dict=True)

	return customer

@frappe.whitelist()
def get_subordinate_sales_persons(current_user: str = None) -> list:
	"""
	Returns all Sales Persons reporting to the current user via the Sales Person hierarchy (lft/rgt)
	or Employee reports_to. Only Administrator falls back to all non-group sales persons.
	"""
	if not current_user:
		current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return []

	# Get linked employee
	employee = frappe.db.get_value(
		"Employee",
		{"user_id": current_user, "status": "Active"},
		["name", "employee_name"],
		as_dict=True,
	)

	sales_person = None
	if employee:
		sales_person = frappe.db.get_value(
			"Sales Person",
			{"employee": employee["name"], "enabled": 1},
			"name",
		)
		if not sales_person:
			sales_person = frappe.db.get_value(
				"Sales Person",
				{"sales_person_name": employee["employee_name"], "enabled": 1},
				"name",
			)

	subordinate_sp_names = set()

	# 1. Check all descendants in Sales Person hierarchy (NestedSet lft/rgt)
	if sales_person:
		sp_bounds = frappe.db.get_value("Sales Person", sales_person, ["lft", "rgt"], as_dict=True)
		if sp_bounds and sp_bounds.get("lft") is not None and sp_bounds.get("rgt") is not None:
			descendants = frappe.get_all(
				"Sales Person",
				filters={
					"lft": [">", sp_bounds.lft],
					"rgt": ["<", sp_bounds.rgt],
					"enabled": 1,
				},
				pluck="name",
			)
			for d in descendants:
				subordinate_sp_names.add(d)
	# 2. Only if user has no Sales Person record, fall back to Employee reports_to
	elif employee:
		reporting_employees = frappe.get_all(
			"Employee",
			filters={"reports_to": employee["name"], "status": "Active"},
			pluck="name",
		)
		if reporting_employees:
			rep_sps = frappe.get_all(
				"Sales Person",
				filters={"employee": ["in", reporting_employees], "enabled": 1},
				pluck="name",
			)
			for sp in rep_sps:
				subordinate_sp_names.add(sp)

	# 3. Administrator fallback when no hierarchy subordinates exist
	if current_user == "Administrator" and not subordinate_sp_names:
		all_sps = frappe.get_all("Sales Person", filters={"enabled": 1, "is_group": 0}, pluck="name")
		for sp in all_sps:
			if sp != sales_person:
				subordinate_sp_names.add(sp)

	if not subordinate_sp_names:
		return []

	sp_fields = ["name", "sales_person_name", "employee", "parent_sales_person"]
	sp_meta = frappe.get_meta("Sales Person")
	if sp_meta.has_field("mobile_no"):
		sp_fields.append("mobile_no")
	if sp_meta.has_field("cell_number"):
		sp_fields.append("cell_number")
	if sp_meta.has_field("phone"):
		sp_fields.append("phone")

	records = frappe.get_all(
		"Sales Person",
		filters={"name": ["in", list(subordinate_sp_names)], "enabled": 1},
		fields=sp_fields,
		order_by="sales_person_name asc",
	)

	emp_ids = [r.employee for r in records if r.employee]
	emp_map = {}
	user_map = {}
	if emp_ids:
		emp_fields = ["name", "employee_name", "designation", "department", "image", "cell_number", "company_email", "user_id"]
		emp_meta = frappe.get_meta("Employee")
		if emp_meta.has_field("mobile_no"):
			emp_fields.append("mobile_no")
		if emp_meta.has_field("emergency_phone_number"):
			emp_fields.append("emergency_phone_number")

		emp_list = frappe.get_all(
			"Employee",
			filters={"name": ["in", emp_ids]},
			fields=emp_fields,
		)
		emp_map = {e.name: e for e in emp_list}

		user_ids = [e.user_id for e in emp_list if e.get("user_id")]
		if user_ids:
			user_fields = ["name", "mobile_no", "phone"]
			user_list = frappe.get_all(
				"User",
				filters={"name": ["in", user_ids]},
				fields=user_fields,
			)
			user_map = {u.name: u for u in user_list}

	res = []
	for r in records:
		emp_data = emp_map.get(r.employee, {})
		user_data = user_map.get(emp_data.get("user_id"), {})

		# Fallback chain for phone number:
		# 1. Sales Person (mobile_no / cell_number / phone)
		# 2. Employee (cell_number / mobile_no / emergency_phone_number)
		# 3. User (mobile_no / phone)
		contact_num = (
			r.get("mobile_no")
			or r.get("cell_number")
			or r.get("phone")
			or emp_data.get("cell_number")
			or emp_data.get("mobile_no")
			or emp_data.get("emergency_phone_number")
			or user_data.get("mobile_no")
			or user_data.get("phone")
		)

		res.append({
			"sales_person": r.name,
			"sales_person_name": r.sales_person_name or r.name,
			"employee": r.employee or emp_data.get("name"),
			"employee_name": emp_data.get("employee_name") or r.sales_person_name or r.name,
			"designation": emp_data.get("designation") or "Sales Executive",
			"department": emp_data.get("department") or "Sales",
			"image": emp_data.get("image"),
			"cell_number": contact_num,
			"company_email": emp_data.get("company_email") or user_data.get("email"),
			"parent_sales_person": r.parent_sales_person,
		})

	return res


@frappe.whitelist()
def get_supervisor_eem_dashboard(
	date: str = None,
	sales_person: str = None,
	status: str = None,
	limit: int = 20,
	limit_start: int = 0,
) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.PermissionError)

	subordinates = get_subordinate_sales_persons(current_user)
	if not subordinates:
		return {
			"is_supervisor": False,
			"target_date": date or frappe.utils.today(),
			"summary": {
				"total_executives": 0,
				"active_now_count": 0,
				"completed_count": 0,
				"not_started_count": 0,
				"total_distance_km": 0.0,
				"total_claims_amount": 0.0,
				"total_site_visits": 0,
			},
			"team_members": [],
			"trips": [],
		}

	target_date = date or frappe.utils.today()

	emp_to_sub = {s["employee"]: s for s in subordinates if s.get("employee")}
	sp_to_sub = {s["sales_person"]: s for s in subordinates}

	target_employees = list(emp_to_sub.keys())
	if sales_person and sales_person not in ("all", "All", ""):
		if sales_person in sp_to_sub and sp_to_sub[sales_person].get("employee"):
			target_employees = [sp_to_sub[sales_person]["employee"]]
		elif sales_person in emp_to_sub:
			target_employees = [sales_person]

	eem_filters = {
		"employee": ["in", target_employees] if target_employees else [""],
		"date": target_date,
	}

	eem_fields = [
		"name",
		"employee",
		"employee_name",
		"date",
		"vehicle_type",
		"rate_per_km",
		"start_time",
		"end_time",
		"start_odometerkm",
		"end_odometerkm",
		"start_lat",
		"start_long",
		"end_lat",
		"end_long",
		"remarks",
		"end_narration",
		"total_distance",
		"odometer_distance",
		"total_travel_expense",
		"total_other_expenses",
		"total_expense",
		"expense_claim_status",
		"docstatus",
		"creation",
		"modified",
	]
	if frappe.db.has_column("Executive Expense Manager", "workflow_state"):
		eem_fields.append("workflow_state")

	eem_records = frappe.get_all(
		"Executive Expense Manager",
		filters=eem_filters,
		fields=eem_fields,
		order_by="start_time desc, modified desc",
	)

	eem_by_emp = {}
	for r in eem_records:
		existing = eem_by_emp.get(r.employee)
		if not existing or (existing.docstatus == 2 and r.docstatus != 2):
			eem_by_emp[r.employee] = r

	eem_names = [r.name for r in eem_records]
	site_visits_by_eem = {}
	if eem_names:
		site_rows = frappe.get_all(
			"Employee Site Tracking",
			filters={"parent": ["in", eem_names]},
			fields=[
				"name",
				"parent as eem_name",
				"customer",
				"site",
				"checkin_time as visit_time",
				"remarks",
				"site_lat",
				"site_long",
				"actual_distance",
				"location_name",
				"address",
				"contact_number",
				"category",
			],
			order_by="checkin_time asc, idx asc",
		)
		for sr in site_rows:
			site_visits_by_eem.setdefault(sr["eem_name"], []).append(sr)

	trips = []
	active_now_count = 0
	completed_count = 0
	not_started_count = 0
	total_dist = 0.0
	total_claims = 0.0
	total_sites = 0

	active_subs = subordinates
	if sales_person and sales_person not in ("all", "All", ""):
		active_subs = [s for s in subordinates if s["sales_person"] == sales_person or s.get("employee") == sales_person]

	for sub in active_subs:
		emp_id = sub.get("employee")
		eem_doc = eem_by_emp.get(emp_id)

		if eem_doc:
			sites = site_visits_by_eem.get(eem_doc.name, [])
			dist_val = float(eem_doc.total_distance or 0.0)
			claim_val = float(eem_doc.total_expense or 0.0)
			total_dist += dist_val
			total_claims += claim_val
			total_sites += len(sites)

			has_started = bool(
				eem_doc.get("start_time")
				or (eem_doc.get("start_lat") and float(eem_doc.get("start_lat") or 0) != 0.0)
				or (eem_doc.get("start_odometerkm") and float(eem_doc.get("start_odometerkm") or 0) > 0)
				or (sites and len(sites) > 0)
			)
			has_ended = bool(
				eem_doc.get("end_odometerkm")
				and float(eem_doc.get("end_odometerkm") or 0) > 0
				and float(eem_doc.get("end_odometerkm") or 0) >= float(eem_doc.get("start_odometerkm") or 0)
			)

			if eem_doc.docstatus == 2:
				trip_status = "REJECTED"
				completed_count += 1
			elif eem_doc.docstatus == 1:
				trip_status = "COMPLETED"
				completed_count += 1
			elif has_ended:
				trip_status = "READY_TO_SUBMIT"
				completed_count += 1
			elif has_started:
				trip_status = "IN_PROGRESS"
				active_now_count += 1
			else:
				trip_status = "NOT_STARTED"
				not_started_count += 1

			trip_item = {
				"eem_name": eem_doc.name,
				"sales_person": sub["sales_person"],
				"sales_person_name": sub["sales_person_name"],
				"employee": emp_id,
				"employee_name": sub["employee_name"],
				"designation": sub["designation"],
				"image": sub["image"],
				"cell_number": sub["cell_number"],
				"company_email": sub["company_email"],
				"date": str(eem_doc.date),
				"trip_status": trip_status,
				"vehicle_type": eem_doc.vehicle_type,
				"rate_per_km": eem_doc.rate_per_km,
				"start_time": str(eem_doc.start_time) if eem_doc.start_time else None,
				"end_time": str(eem_doc.end_time) if (has_ended or eem_doc.docstatus == 1) and eem_doc.end_time else None,
				"start_odometerkm": eem_doc.start_odometerkm,
				"end_odometerkm": eem_doc.end_odometerkm,
				"start_lat": eem_doc.get("start_lat"),
				"start_long": eem_doc.get("start_long"),
				"end_lat": eem_doc.get("end_lat"),
				"end_long": eem_doc.get("end_long"),
				"remarks": eem_doc.get("remarks"),
				"end_narration": eem_doc.get("end_narration"),
				"total_distance": dist_val,
				"total_travel_expense": float(eem_doc.total_travel_expense or 0.0),
				"total_other_expenses": float(eem_doc.total_other_expenses or 0.0),
				"total_expense": claim_val,
				"docstatus": eem_doc.docstatus,
				"workflow_state": eem_doc.get("workflow_state") or "",
				"workflow_actions": _get_eem_workflow_actions(eem_doc.name),
				"site_visits": sites,
				"site_visits_count": len(sites),
			}
			trips.append(trip_item)
			sub["today_trip_status"] = trip_status
			sub["today_eem_name"] = eem_doc.name
		else:
			not_started_count += 1
			sub["today_trip_status"] = "NOT_STARTED"
			sub["today_eem_name"] = None
			trips.append({
				"eem_name": None,
				"sales_person": sub["sales_person"],
				"sales_person_name": sub["sales_person_name"],
				"employee": emp_id,
				"employee_name": sub["employee_name"],
				"designation": sub["designation"],
				"image": sub["image"],
				"cell_number": sub["cell_number"],
				"company_email": sub["company_email"],
				"date": str(target_date),
				"trip_status": "NOT_STARTED",
				"vehicle_type": "-",
				"rate_per_km": 0,
				"start_time": None,
				"end_time": None,
				"start_odometerkm": 0,
				"end_odometerkm": 0,
				"total_distance": 0,
				"total_expense": 0,
				"docstatus": 0,
				"workflow_state": "",
				"workflow_actions": [],
				"site_visits": [],
				"site_visits_count": 0,
			})

	if status and status not in ("all", "All", ""):
		if status == "ACTIVE":
			trips = [t for t in trips if t["trip_status"] == "IN_PROGRESS"]
		elif status == "COMPLETED":
			trips = [t for t in trips if t["trip_status"] in ("COMPLETED", "READY_TO_SUBMIT")]
		elif status == "NOT_STARTED":
			trips = [t for t in trips if t["trip_status"] == "NOT_STARTED"]

	return {
		"is_supervisor": True,
		"target_date": str(target_date),
		"summary": {
			"total_executives": len(subordinates),
			"active_now_count": active_now_count,
			"completed_count": completed_count,
			"not_started_count": not_started_count,
			"total_distance_km": round(total_dist, 2),
			"total_claims_amount": round(total_claims, 2),
			"total_site_visits": total_sites,
		},
		"team_members": subordinates,
		"trips": trips,
	}


@frappe.whitelist()
def get_supervisor_team_eem_detail(eem_name: str) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.PermissionError)

	if not eem_name:
		return {}

	doc = frappe.get_doc("Executive Expense Manager", eem_name)
	doc_dict = doc.as_dict()

	if doc.employee:
		emp = frappe.db.get_value(
			"Employee",
			doc.employee,
			["name", "employee_name", "designation", "image", "cell_number", "company_email"],
			as_dict=True,
		)
		doc_dict["employee_details"] = emp

	has_started = bool(
		doc.start_time
		or (doc.start_lat and float(doc.start_lat or 0) != 0.0)
		or (doc.start_odometerkm and float(doc.start_odometerkm or 0) > 0)
		or (doc.employee_site_tracking and len(doc.employee_site_tracking) > 0)
	)
	has_ended = bool(
		doc.end_odometerkm
		and float(doc.end_odometerkm or 0) > 0
		and float(doc.end_odometerkm or 0) >= float(doc.start_odometerkm or 0)
	)

	if doc.docstatus == 2:
		doc_dict["trip_status"] = "REJECTED"
	elif doc.docstatus == 1:
		doc_dict["trip_status"] = "COMPLETED"
	elif has_ended:
		doc_dict["trip_status"] = "READY_TO_SUBMIT"
	elif has_started:
		doc_dict["trip_status"] = "IN_PROGRESS"
	else:
		doc_dict["trip_status"] = "NOT_STARTED"

	doc_dict["workflow_state"] = doc.get("workflow_state") or ""
	doc_dict["workflow_actions"] = _get_eem_workflow_actions(doc)

	return doc_dict


def _get_eem_workflow_actions(eem_doc_or_name) -> list:
	"""Return workflow action names available to the current user for an EEM doc."""
	try:
		from frappe.model.workflow import get_transitions

		doc = (
			frappe.get_doc("Executive Expense Manager", eem_doc_or_name)
			if isinstance(eem_doc_or_name, str)
			else eem_doc_or_name
		)
		return [t.get("action") for t in get_transitions(doc) if t.get("action")]
	except Exception:
		return []


@frappe.whitelist()
def apply_eem_workflow_action(eem_name: str, action: str) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	if not eem_name or not action:
		frappe.throw(_("Trip name and workflow action are required."))

	from frappe.model.workflow import apply_workflow, get_transitions

	doc = frappe.get_doc("Executive Expense Manager", eem_name)
	allowed_actions = [t.get("action") for t in get_transitions(doc) if t.get("action")]
	if action not in allowed_actions:
		frappe.throw(
			_("You are not permitted to perform '{0}' on {1} in its current state ({2}).").format(
				action, eem_name, doc.get("workflow_state") or doc.docstatus
			),
			frappe.PermissionError,
		)

	updated_doc = apply_workflow(doc, action)
	return {
		"eem_name": updated_doc.name,
		"workflow_state": updated_doc.get("workflow_state") or "",
		"docstatus": updated_doc.docstatus,
	}


@frappe.whitelist()
def get_stock_items(
	search_term: str = None,
	warehouse: str = None,
	item_group: str = None,
	limit: int = 20,
	limit_start: int = 0,
	sort_by: str = "actual_qty",
	sort_order: str = "desc",
) -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return {"items": [], "total_count": 0}

	try:
		limit = min(int(limit), 100) if limit else 20
		limit_start = int(limit_start) if limit_start else 0
	except (ValueError, TypeError):
		limit = 20
		limit_start = 0

	item_tbl = frappe.qb.DocType("Item")
	bin_tbl = frappe.qb.DocType("Bin")

	query = (
		frappe.qb.from_(item_tbl)
		.left_join(bin_tbl)
		.on(bin_tbl.item_code == item_tbl.name)
		.select(
			item_tbl.name.as_("item_code"),
			item_tbl.item_name,
			item_tbl.item_group,
			item_tbl.stock_uom,
			item_tbl.brand,
			item_tbl.image,
			item_tbl.has_batch_no,
			item_tbl.has_serial_no,
			Coalesce(Sum(bin_tbl.actual_qty), 0).as_("actual_qty"),
			Coalesce(Sum(bin_tbl.projected_qty), 0).as_("projected_qty"),
			Coalesce(Sum(bin_tbl.reserved_qty), 0).as_("reserved_qty"),
			Coalesce(Sum(bin_tbl.reserved_stock), 0).as_("reserved_stock"),
			Coalesce(Avg(bin_tbl.valuation_rate), 0).as_("valuation_rate"),
			Count(bin_tbl.warehouse).distinct().as_("warehouse_count"),
		)
		.where(item_tbl.disabled == 0)
		.groupby(item_tbl.name)
	)

	if search_term and search_term.strip():
		st = f"%{search_term.strip()}%"
		query = query.where(
			(item_tbl.name.like(st))
			| (item_tbl.item_name.like(st))
			| (item_tbl.description.like(st))
			| (item_tbl.brand.like(st))
		)

	if item_group and item_group not in ("all", "All", ""):
		query = query.where(item_tbl.item_group == item_group)

	if warehouse and warehouse not in ("all", "All", ""):
		query = query.where(bin_tbl.warehouse == warehouse)

	# Execute items query
	items = (
		query.orderby(Coalesce(Sum(bin_tbl.actual_qty), 0), order=frappe.qb.desc)
		.orderby(item_tbl.item_name, order=frappe.qb.asc)
		.offset(limit_start)
		.limit(limit)
		.run(as_dict=True)
	)

	item_codes = [it["item_code"] for it in items]
	bin_map = {}
	in_transit_map = {}
	if item_codes:
		bin_rows = frappe.get_all(
			"Bin",
			filters={"item_code": ["in", item_codes]},
			fields=[
				"name as bin_name",
				"item_code",
				"warehouse",
				"actual_qty",
				"projected_qty",
				"reserved_qty",
				"reserved_stock",
				"valuation_rate",
			],
			order_by="actual_qty desc, warehouse asc",
		)
		for br in bin_rows:
			br["actual_qty"] = float(br.get("actual_qty") or 0.0)
			br["projected_qty"] = float(br.get("projected_qty") or 0.0)
			br["reserved_qty"] = float(br.get("reserved_qty") or 0.0)
			br["reserved_stock"] = float(br.get("reserved_stock") or 0.0)
			br["valuation_rate"] = float(br.get("valuation_rate") or 0.0)
			if br["actual_qty"] > 0 or br["projected_qty"] > 0:
				bin_map.setdefault(br["item_code"], []).append(br)

		# Fetch In-Transit details from mobibiz serv or fallback query
		try:
			from tqerp_mobibiz_serv.api import get_in_transit_item_details
			transit_resp = get_in_transit_item_details()
			if transit_resp and isinstance(transit_resp, dict) and transit_resp.get("data"):
				for tr in transit_resp["data"]:
					it_code = tr.get("item")
					if it_code in item_codes:
						in_transit_map.setdefault(it_code, []).append(tr)
		except Exception:
			pii = frappe.qb.DocType("Purchase Invoice Item")
			pi = frappe.qb.DocType("Purchase Invoice")
			pending_qty = pii.qty - Coalesce(pii.received_qty, 0)
			transit_q = (
				frappe.qb.from_(pii)
				.inner_join(pi).on(pii.parent == pi.name)
				.select(
					pii.item_code.as_("item"),
					pii.item_name,
					pending_qty.as_("qty"),
					pi.name.as_("purchase_invoice_number"),
					pi.posting_date.as_("date_of_purchase"),
					pi.supplier,
					pi.supplier_name,
				)
				.where(pi.docstatus == 1)
				.where(pi.is_return == 0)
				.where(Coalesce(pi.update_stock, 0) == 0)
				.where(pending_qty > 0)
				.where(pii.item_code.isin(item_codes))
				.orderby(pi.posting_date, order=frappe.qb.desc)
			)
			for tr in transit_q.run(as_dict=True):
				in_transit_map.setdefault(tr.get("item"), []).append(tr)

	for item in items:
		item["actual_qty"] = float(item.get("actual_qty") or 0.0)
		item["projected_qty"] = float(item.get("projected_qty") or 0.0)
		item["reserved_qty"] = float(item.get("reserved_qty") or 0.0)
		item["reserved_stock"] = float(item.get("reserved_stock") or 0.0)
		item["valuation_rate"] = float(item.get("valuation_rate") or 0.0)
		item["stock_value"] = round(item["actual_qty"] * item["valuation_rate"], 2)
		item["warehouses"] = bin_map.get(item["item_code"], [])
		item["warehouse_count"] = len(item["warehouses"])
		
		item_transits = in_transit_map.get(item["item_code"], [])
		item["in_transit_records"] = item_transits
		item["in_transit_qty"] = float(sum(float(t.get("qty") or 0.0) for t in item_transits))

	# Count query
	count_q = (
		frappe.qb.from_(item_tbl)
		.left_join(bin_tbl)
		.on(bin_tbl.item_code == item_tbl.name)
		.select(Count(item_tbl.name).distinct().as_("cnt"))
		.where(item_tbl.disabled == 0)
	)
	if search_term and search_term.strip():
		st = f"%{search_term.strip()}%"
		count_q = count_q.where(
			(item_tbl.name.like(st))
			| (item_tbl.item_name.like(st))
			| (item_tbl.description.like(st))
			| (item_tbl.brand.like(st))
		)
	if item_group and item_group not in ("all", "All", ""):
		count_q = count_q.where(item_tbl.item_group == item_group)
	if warehouse and warehouse not in ("all", "All", ""):
		count_q = count_q.where(bin_tbl.warehouse == warehouse)

	cnt_res = count_q.run(as_dict=True)
	total_count = int(cnt_res[0].cnt or 0) if cnt_res else len(items)

	return {
		"items": items,
		"total_count": total_count,
	}


@frappe.whitelist()
def get_stock_meta_filters() -> dict:
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		return {"warehouses": [], "item_groups": [], "stats": {}}

	wh_tbl = frappe.qb.DocType("Warehouse")
	item_tbl = frappe.qb.DocType("Item")
	bin_tbl = frappe.qb.DocType("Bin")

	# 1. Fetch all active non-group warehouses
	wh_rows = (
		frappe.qb.from_(wh_tbl)
		.select(wh_tbl.name)
		.where((wh_tbl.is_group == 0) & (wh_tbl.disabled == 0))
		.orderby(wh_tbl.name, order=frappe.qb.asc)
		.run(as_dict=True)
	)
	warehouses = [w["name"] for w in wh_rows if w.get("name")]

	# 2. Fetch all active item groups
	ig_rows = (
		frappe.qb.from_(item_tbl)
		.select(item_tbl.item_group.as_("name"))
		.distinct()
		.where((item_tbl.disabled == 0) & (item_tbl.item_group.isnotnull()) & (item_tbl.item_group != ""))
		.orderby(item_tbl.item_group, order=frappe.qb.asc)
		.run(as_dict=True)
	)
	item_groups = [g["name"] for g in ig_rows if g.get("name")]

	# 3. Total items count (active items in catalog)
	total_items_q = (
		frappe.qb.from_(item_tbl)
		.select(Count(item_tbl.name).as_("cnt"))
		.where(item_tbl.disabled == 0)
	)
	total_items_res = total_items_q.run(as_dict=True)
	total_items_cnt = int(total_items_res[0].cnt or 0) if total_items_res else 0

	# 4. Total stock units across all bins
	stats_q = (
		frappe.qb.from_(bin_tbl)
		.select(
			Coalesce(Sum(bin_tbl.actual_qty), 0).as_("total_actual_qty"),
			Coalesce(Sum(bin_tbl.projected_qty), 0).as_("total_available_qty"),
		)
	)
	bin_stats = stats_q.run(as_dict=True)

	in_stock_q = (
		frappe.qb.from_(bin_tbl)
		.select(Count(bin_tbl.item_code).distinct().as_("in_stock_items"))
		.where(bin_tbl.actual_qty > 0)
	)
	in_stock_bins = in_stock_q.run(as_dict=True)

	total_in_transit = 0.0
	try:
		from tqerp_mobibiz_serv.api import get_in_transit_item_details
		transit_resp = get_in_transit_item_details()
		if transit_resp and isinstance(transit_resp, dict) and transit_resp.get("data"):
			total_in_transit = float(sum(float(r.get("qty") or 0.0) for r in transit_resp["data"]))
	except Exception:
		pass

	bs = bin_stats[0] if bin_stats else {}
	is_cnt = in_stock_bins[0].get("in_stock_items") if in_stock_bins else 0

	stats = {
		"total_items": total_items_cnt,
		"total_warehouses": len(warehouses),
		"total_actual_qty": float(bs.get("total_actual_qty") or 0.0),
		"total_available_qty": float(bs.get("total_available_qty") or 0.0),
		"total_in_transit_qty": float(total_in_transit),
		"in_stock_items": int(is_cnt or 0),
	}

	return {
		"warehouses": warehouses,
		"item_groups": item_groups,
		"stats": stats,
	}


# =====================================================================
# SUPERVISOR TEAM SALES BILLING & OUTSTANDING MODULE
# =====================================================================

def _resolve_team_date_range(period="current_month", from_date=None, to_date=None):
	"""
	Resolves period into (period, f_date, t_date, prev_f_date, prev_t_date).
	"""
	from frappe.utils import today, get_first_day, get_last_day, add_days, add_months, getdate
	cur_today = today()
	cur_date = getdate(cur_today)

	if period == "today":
		f_date = cur_today
		t_date = cur_today
		prev_f_date = add_days(cur_today, -1)
		prev_t_date = add_days(cur_today, -1)
	elif period == "this_week":
		days_since_monday = cur_date.weekday()
		f_date = add_days(cur_today, -days_since_monday)
		t_date = cur_today
		prev_f_date = add_days(f_date, -7)
		prev_t_date = add_days(t_date, -7)
	elif period in ("current_month", "this_month", "month"):
		f_date = get_first_day(cur_today)
		t_date = cur_today
		prev_month_day = add_months(cur_today, -1)
		prev_f_date = get_first_day(prev_month_day)
		prev_t_date = get_last_day(prev_month_day)
		period = "current_month"
	elif period in ("this_quarter", "quarter"):
		cur_m = cur_date.month
		q_start_m = ((cur_m - 1) // 3) * 3 + 1
		f_date = f"{cur_date.year}-{q_start_m:02d}-01"
		t_date = cur_today
		prev_quarter_day = add_months(f_date, -1)
		prev_q_date = getdate(prev_quarter_day)
		prev_q_start_m = ((prev_q_date.month - 1) // 3) * 3 + 1
		prev_f_date = f"{prev_q_date.year}-{prev_q_start_m:02d}-01"
		prev_t_date = add_days(f_date, -1)
	elif period in ("this_year", "year"):
		f_date = f"{cur_date.year}-01-01"
		t_date = cur_today
		prev_f_date = f"{cur_date.year - 1}-01-01"
		prev_t_date = f"{cur_date.year - 1}-12-31"
	elif period == "custom" and from_date:
		f_date = str(from_date)
		t_date = str(to_date) if to_date else cur_today
		span_days = max(1, (getdate(t_date) - getdate(f_date)).days)
		prev_t_date = add_days(f_date, -1)
		prev_f_date = add_days(prev_t_date, -span_days)
	else:
		f_date = get_first_day(cur_today)
		t_date = cur_today
		prev_month_day = add_months(cur_today, -1)
		prev_f_date = get_first_day(prev_month_day)
		prev_t_date = get_last_day(prev_month_day)
		period = "current_month"

	return period, str(f_date), str(t_date), str(prev_f_date), str(prev_t_date)


def _get_supervisor_team_context(current_user=None):
	"""
	Returns (is_supervisor, my_sp, subordinates, team_members, all_team_sp_names)
	where team_members is a structured list for UI selection.
	"""
	if not current_user:
		current_user = frappe.session.user

	employee = frappe.db.get_value(
		"Employee",
		{"user_id": current_user, "status": "Active"},
		["name", "employee_name", "image", "cell_number"],
		as_dict=True,
	)
	my_sp = None
	if employee:
		my_sp = frappe.db.get_value(
			"Sales Person",
			{"employee": employee["name"], "enabled": 1},
			["name", "sales_person_name"],
			as_dict=True,
		)
		if not my_sp and employee.get("employee_name"):
			my_sp = frappe.db.get_value(
				"Sales Person",
				{"sales_person_name": employee["employee_name"], "enabled": 1},
				["name", "sales_person_name"],
				as_dict=True,
			)

	subordinates = get_subordinate_sales_persons(current_user)
	is_supervisor = bool(subordinates)

	team_members = []
	seen_sps = set()

	if my_sp:
		team_members.append({
			"sales_person": my_sp.name,
			"sales_person_name": f"{my_sp.sales_person_name} (Me)",
			"employee_name": employee["employee_name"] if employee else my_sp.sales_person_name,
			"image": employee.get("image") if employee else None,
			"cell_number": employee.get("cell_number") if employee else None,
			"is_current_user": True,
		})
		seen_sps.add(my_sp.name)

	for sub in subordinates:
		sp_name = sub.get("sales_person")
		if sp_name and sp_name not in seen_sps:
			seen_sps.add(sp_name)
			team_members.append({
				"sales_person": sp_name,
				"sales_person_name": sub.get("sales_person_name") or sp_name,
				"employee_name": sub.get("employee_name") or sp_name,
				"designation": sub.get("designation") or "Sales Executive",
				"department": sub.get("department") or "Sales",
				"image": sub.get("image"),
				"cell_number": sub.get("cell_number"),
				"company_email": sub.get("company_email"),
				"is_current_user": False,
			})

	all_team_sp_names = list(seen_sps)
	return is_supervisor, my_sp, subordinates, team_members, all_team_sp_names


def _resolve_sp_names_map():
	"""
	Returns a mapping of sales_person id -> sales_person_name.
	"""
	sps = frappe.get_all("Sales Person", fields=["name", "sales_person_name"])
	return {s["name"]: (s.get("sales_person_name") or s["name"]) for s in sps}


def _get_attributed_invoices(target_sps, from_date=None, to_date=None, customer_group=None, outstanding_only=False, is_admin_all=False):
	"""
	Dual-layer resolution:
	1. Explicit Sales Invoice -> Sales Team child records matching target_sps
	2. Fallback: Customer -> Sales Team child records matching target_sps
	Returns list of dictionaries representing attributed invoice slices:
	[{
	    invoice_name, customer, customer_name, posting_date, due_date,
	    grand_total, outstanding_amount, status, docstatus, territory,
	    sales_person, sales_person_name, allocated_percentage,
	    allocated_grand_total, allocated_outstanding, allocated_paid
	}]
	"""
	from frappe.utils import flt, getdate, today, date_diff

	sp_names_map = _resolve_sp_names_map()

	# If target_sps provided, get explicit invoice sales team
	invoice_st_records = []
	all_invoices_with_st = set()
	if target_sps:
		inv_st_rows = frappe.db.sql("""
			SELECT 
				st.parent as invoice_name,
				st.sales_person,
				st.allocated_percentage
			FROM `tabSales Team` st
			WHERE st.parenttype = 'Sales Invoice'
			  AND st.sales_person IN %(sps)s
		""", {"sps": tuple(target_sps)}, as_dict=True)
		invoice_st_records = inv_st_rows

		all_st_invoices = frappe.db.sql("""
			SELECT DISTINCT parent FROM `tabSales Team` WHERE parenttype = 'Sales Invoice'
		""", pluck=True)
		all_invoices_with_st = set(all_st_invoices)

	# Customer-level fallback sales team
	cust_st_map = {}
	if target_sps:
		cust_st_rows = frappe.db.sql("""
			SELECT 
				st.parent as customer,
				st.sales_person,
				st.allocated_percentage
			FROM `tabSales Team` st
			WHERE st.parenttype = 'Customer'
			  AND st.sales_person IN %(sps)s
		""", {"sps": tuple(target_sps)}, as_dict=True)
		for r in cust_st_rows:
			cust_st_map.setdefault(r["customer"], []).append(r)

	# Invoices directly matching
	explicit_inv_names = {r["invoice_name"] for r in invoice_st_records}
	fallback_customers = set(cust_st_map.keys())

	# Conditions for Sales Invoice fetch
	conditions = ["si.docstatus = 1"]
	params = {}

	if from_date and to_date:
		conditions.append("si.posting_date >= %(from_date)s AND si.posting_date <= %(to_date)s")
		params["from_date"] = from_date
		params["to_date"] = to_date
	elif from_date:
		conditions.append("si.posting_date >= %(from_date)s")
		params["from_date"] = from_date
	elif to_date:
		conditions.append("si.posting_date <= %(to_date)s")
		params["to_date"] = to_date

	if outstanding_only:
		conditions.append("si.outstanding_amount > 0")

	if customer_group and customer_group not in ("all", "All", ""):
		conditions.append("si.customer_group = %(customer_group)s")
		params["customer_group"] = customer_group

	# Attribution filter
	if target_sps:
		sub_conds = []
		if explicit_inv_names:
			sub_conds.append("si.name IN %(explicit_inv_names)s")
			params["explicit_inv_names"] = tuple(explicit_inv_names)
		if fallback_customers:
			if all_invoices_with_st:
				sub_conds.append("(si.customer IN %(fallback_customers)s AND si.name NOT IN %(all_invoices_with_st)s)")
				params["all_invoices_with_st"] = tuple(all_invoices_with_st)
			else:
				sub_conds.append("si.customer IN %(fallback_customers)s")
			params["fallback_customers"] = tuple(fallback_customers)

		if sub_conds:
			conditions.append("(" + " OR ".join(sub_conds) + ")")
		elif is_admin_all:
			# If admin selected all and no sales team configured yet, allow all submitted invoices
			pass
		else:
			return []
	elif not is_admin_all:
		return []

	where_clause = " AND ".join(conditions)
	raw_invoices = frappe.db.sql(f"""
		SELECT 
			si.name, si.customer, si.customer_name, si.posting_date, si.due_date,
			si.total, si.net_total, si.total_taxes_and_charges, si.grand_total, si.rounded_total,
			si.outstanding_amount, si.status, si.docstatus, si.territory
		FROM `tabSales Invoice` si
		WHERE {where_clause}
		ORDER BY si.posting_date DESC, si.creation DESC
	""", params, as_dict=True)

	# Pre-index explicit invoice st rows
	inv_to_st = {}
	for st in invoice_st_records:
		inv_to_st.setdefault(st["invoice_name"], []).append(st)

	results = []
	for inv in raw_invoices:
		inv_name = inv["name"]
		# If Net Total is available in an invoice use it, else use Total
		net_tot = flt(inv["net_total"]) if (inv.get("net_total") is not None and flt(inv.get("net_total")) != 0.0) else None
		total_amt = net_tot if net_tot is not None else flt(inv.get("total") or 0.0)
		tax_amt = flt(inv.get("total_taxes_and_charges") or 0.0)
		rounded_tot = flt(inv["rounded_total"]) if (inv.get("rounded_total") is not None and flt(inv.get("rounded_total")) != 0.0) else None
		gt = rounded_tot if rounded_tot is not None else flt(inv.get("grand_total") or 0.0)
		out = flt(inv.get("outstanding_amount") or 0.0)

		# 1. Check explicit invoice sales team
		if inv_name in inv_to_st:
			for st in inv_to_st[inv_name]:
				pct = flt(st.get("allocated_percentage") or 100.0)
				ratio = (pct / 100.0) if pct > 0 else 1.0
				sp_id = st["sales_person"]
				results.append({
					"invoice_name": inv_name,
					"customer": inv["customer"],
					"customer_name": inv["customer_name"] or inv["customer"],
					"posting_date": str(inv["posting_date"]),
					"due_date": str(inv.get("due_date") or inv["posting_date"]),
					"total": total_amt,
					"net_total": flt(inv.get("net_total") or 0.0),
					"total_taxes_and_charges": tax_amt,
					"grand_total": gt,
					"rounded_total": rounded_tot,
					"outstanding_amount": out,
					"status": inv["status"],
					"docstatus": inv["docstatus"],
					"territory": inv.get("territory"),
					"sales_person": sp_id,
					"sales_person_name": sp_names_map.get(sp_id, sp_id),
					"allocated_percentage": pct,
					"allocated_total": round(total_amt * ratio, 2),
					"allocated_tax": round(tax_amt * ratio, 2),
					"allocated_grand_total": round(gt * ratio, 2),
					"allocated_outstanding": round(out * ratio, 2),
					"allocated_paid": round(max(0.0, (gt - out) * ratio), 2),
				})
		# 2. Check fallback customer sales team
		elif inv["customer"] in cust_st_map:
			for st in cust_st_map[inv["customer"]]:
				pct = flt(st.get("allocated_percentage") or 100.0)
				ratio = (pct / 100.0) if pct > 0 else 1.0
				sp_id = st["sales_person"]
				results.append({
					"invoice_name": inv_name,
					"customer": inv["customer"],
					"customer_name": inv["customer_name"] or inv["customer"],
					"posting_date": str(inv["posting_date"]),
					"due_date": str(inv.get("due_date") or inv["posting_date"]),
					"total": total_amt,
					"net_total": flt(inv.get("net_total") or 0.0),
					"total_taxes_and_charges": tax_amt,
					"grand_total": gt,
					"rounded_total": rounded_tot,
					"outstanding_amount": out,
					"status": inv["status"],
					"docstatus": inv["docstatus"],
					"territory": inv.get("territory"),
					"sales_person": sp_id,
					"sales_person_name": sp_names_map.get(sp_id, sp_id),
					"allocated_percentage": pct,
					"allocated_total": round(total_amt * ratio, 2),
					"allocated_tax": round(tax_amt * ratio, 2),
					"allocated_grand_total": round(gt * ratio, 2),
					"allocated_outstanding": round(out * ratio, 2),
					"allocated_paid": round(max(0.0, (gt - out) * ratio), 2),
				})
		# 3. Unassigned / Admin Fallback
		elif is_admin_all:
			results.append({
				"invoice_name": inv_name,
				"customer": inv["customer"],
				"customer_name": inv["customer_name"] or inv["customer"],
				"posting_date": str(inv["posting_date"]),
				"due_date": str(inv.get("due_date") or inv["posting_date"]),
				"total": total_amt,
				"net_total": flt(inv.get("net_total") or 0.0),
				"total_taxes_and_charges": tax_amt,
				"grand_total": gt,
				"rounded_total": rounded_tot,
				"outstanding_amount": out,
				"status": inv["status"],
				"docstatus": inv["docstatus"],
				"territory": inv.get("territory"),
				"sales_person": "Unassigned",
				"sales_person_name": "Direct / Company Sales",
				"allocated_percentage": 100.0,
				"allocated_total": total_amt,
				"allocated_tax": tax_amt,
				"allocated_grand_total": gt,
				"allocated_outstanding": out,
				"allocated_paid": round(max(0.0, gt - out), 2),
			})

	return results


@frappe.whitelist()
def get_supervisor_team_sales_summary(
	period: str = "current_month",
	from_date: str = None,
	to_date: str = None,
	sales_person: str = None,
	customer_group: str = None,
) -> dict:
	"""
	Returns team billing totals, time-series metrics, and subordinate contribution leaderboard.
	"""
	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	is_supervisor, my_sp, subordinates, team_members, all_team_sp_names = _get_supervisor_team_context(current_user)

	period, f_date, t_date, prev_f_date, prev_t_date = _resolve_team_date_range(period, from_date, to_date)

	# Determine targeted sales persons
	roles = set(frappe.get_roles(current_user))
	is_admin = current_user == "Administrator" or bool(roles.intersection({"System Manager", "Sales Manager", "Sales Master Manager"}))

	target_sps = []
	if sales_person in ("me", "Me", "current", "Current"):
		target_sps = [my_sp.name] if my_sp else []
	elif sales_person and sales_person not in ("all", "All", ""):
		target_sps = [sales_person]
	else:
		target_sps = all_team_sp_names

	# Current Period Invoices
	is_admin_all = bool(is_admin and (not sales_person or sales_person in ("all", "All")))
	current_slices = _get_attributed_invoices(
		target_sps=target_sps,
		from_date=f_date,
		to_date=t_date,
		customer_group=customer_group,
		outstanding_only=False,
		is_admin_all=is_admin_all,
	)

	# Aggregate Summary
	total_amount = sum(r["allocated_total"] for r in current_slices)
	total_tax = sum(r["allocated_tax"] for r in current_slices)
	total_grand_total = sum(r["allocated_grand_total"] for r in current_slices)
	total_billed = total_grand_total
	total_paid = sum(r["allocated_paid"] for r in current_slices)
	total_unpaid = sum(r["allocated_outstanding"] for r in current_slices)
	distinct_inv_names = {r["invoice_name"] for r in current_slices}
	total_invoices = len(distinct_inv_names)

	paid_percentage = (total_paid / total_billed * 100.0) if total_billed > 0 else 0.0

	# Previous Period Invoices (for growth metric)
	prev_slices = _get_attributed_invoices(
		target_sps=target_sps,
		from_date=prev_f_date,
		to_date=prev_t_date,
		customer_group=customer_group,
		outstanding_only=False,
		is_admin_all=is_admin_all,
	)
	prev_period_billed = sum(r["allocated_grand_total"] for r in prev_slices)
	growth_percentage = 0.0
	if prev_period_billed > 0:
		growth_percentage = ((total_billed - prev_period_billed) / prev_period_billed) * 100.0

	# Leaderboard / Team Member Breakdown
	member_stats = {}
	for r in current_slices:
		sp_key = r["sales_person"]
		if sp_key not in member_stats:
			member_stats[sp_key] = {
				"total_amount": 0.0,
				"total_tax": 0.0,
				"total_billed": 0.0,
				"invoice_names": set(),
				"total_paid": 0.0,
				"total_unpaid": 0.0,
			}
		member_stats[sp_key]["total_amount"] += r["allocated_total"]
		member_stats[sp_key]["total_tax"] += r["allocated_tax"]
		member_stats[sp_key]["total_billed"] += r["allocated_grand_total"]
		member_stats[sp_key]["invoice_names"].add(r["invoice_name"])
		member_stats[sp_key]["total_paid"] += r["allocated_paid"]
		member_stats[sp_key]["total_unpaid"] += r["allocated_outstanding"]

	enriched_members = []
	for tm in team_members:
		sp_id = tm["sales_person"]
		st = member_stats.get(sp_id, {"total_amount": 0.0, "total_tax": 0.0, "total_billed": 0.0, "invoice_names": set(), "total_paid": 0.0, "total_unpaid": 0.0})
		b_amt = round(st["total_billed"], 2)
		contrib = round((b_amt / total_billed * 100.0), 1) if total_billed > 0 else 0.0
		enriched_members.append({
			**tm,
			"total_amount": round(st.get("total_amount", 0.0), 2),
			"total_tax": round(st.get("total_tax", 0.0), 2),
			"total_billed": b_amt,
			"invoice_count": len(st["invoice_names"]),
			"total_paid": round(st["total_paid"], 2),
			"total_unpaid": round(st["total_unpaid"], 2),
			"contribution_percentage": contrib,
		})

	# Sort enriched members: Current user first, then highest billed
	enriched_members.sort(key=lambda m: (not m.get("is_current_user", False), -m["total_billed"]))

	# Recent Invoices (up to 500 for client-side pagination)
	seen_invoices = set()
	recent_invoices = []
	for r in current_slices:
		if r["invoice_name"] not in seen_invoices:
			seen_invoices.add(r["invoice_name"])
			recent_invoices.append({
				"name": r["invoice_name"],
				"customer": r["customer"],
				"customer_name": r["customer_name"],
				"posting_date": r["posting_date"],
				"due_date": r["due_date"],
				"total": r.get("total", 0.0),
				"net_total": r.get("net_total", 0.0),
				"total_taxes_and_charges": r.get("total_taxes_and_charges", 0.0),
				"grand_total": r["grand_total"],
				"outstanding_amount": r["outstanding_amount"],
				"status": r["status"],
				"sales_person_name": r["sales_person_name"],
			})
		if len(recent_invoices) >= 500:
			break

	return {
		"is_supervisor": is_supervisor,
		"period": period,
		"from_date": f_date,
		"to_date": t_date,
		"selected_sales_person": sales_person or "all",
		"summary": {
			"total_amount": round(total_amount, 2),
			"total_tax": round(total_tax, 2),
			"total_grand_total": round(total_grand_total, 2),
			"total_billed": round(total_billed, 2),
			"total_invoices": total_invoices,
			"total_paid": round(total_paid, 2),
			"total_unpaid": round(total_unpaid, 2),
			"paid_percentage": round(paid_percentage, 1),
			"previous_period_billed": round(prev_period_billed, 2),
			"growth_percentage": round(growth_percentage, 1),
		},
		"team_members": enriched_members,
		"recent_invoices": recent_invoices,
	}


@frappe.whitelist()
def get_supervisor_team_outstanding(
	sales_person: str = "all",
	status_filter: str = "all",       # "all", "overdue", "current"
	aging_bucket: str = "all",        # "all", "not_due", "1-30", "31-60", "61-90", "90+"
	search_term: str = None,
	customer_group: str = None,
	sort_by: str = "outstanding_desc", # "outstanding_desc", "overdue_desc", "customer_asc"
	limit: int = 50,
	limit_start: int = 0,
) -> dict:
	"""
	Returns customer-level and invoice-level outstanding receivables with aging brackets and contact info.
	"""
	from frappe.utils import today, getdate, date_diff, flt

	current_user = frappe.session.user
	if not current_user or current_user == "Guest":
		frappe.throw(_("Not logged in"), frappe.AuthenticationError)

	is_supervisor, my_sp, subordinates, team_members, all_team_sp_names = _get_supervisor_team_context(current_user)

	roles = set(frappe.get_roles(current_user))
	is_admin = current_user == "Administrator" or bool(roles.intersection({"System Manager", "Sales Manager", "Sales Master Manager"}))

	target_sps = []
	if sales_person in ("me", "Me", "current", "Current"):
		target_sps = [my_sp.name] if my_sp else []
	elif sales_person and sales_person not in ("all", "All", ""):
		target_sps = [sales_person]
	else:
		target_sps = all_team_sp_names

	is_admin_all = bool(is_admin and (not sales_person or sales_person in ("all", "All")))

	# Fetch outstanding invoices (unpaid, docstatus=1)
	unpaid_slices = _get_attributed_invoices(
		target_sps=target_sps,
		customer_group=customer_group,
		outstanding_only=True,
		is_admin_all=is_admin_all,
	)

	today_date = getdate(today())

	# Calculate aging for all unpaid invoices
	aging_totals = {
		"not_due": 0.0,
		"1-30": 0.0,
		"31-60": 0.0,
		"61-90": 0.0,
		"90+": 0.0,
	}
	total_outstanding = 0.0
	total_overdue = 0.0
	total_current = 0.0

	customer_groups = {}
	for r in unpaid_slices:
		amt = r["allocated_outstanding"]
		if amt <= 0:
			continue

		due = getdate(r.get("due_date") or r["posting_date"])
		diff = date_diff(today_date, due)

		if diff > 0:
			is_ovd = True
			ovd_days = diff
			total_overdue += amt
			if diff <= 30:
				bucket = "1-30"
			elif diff <= 60:
				bucket = "31-60"
			elif diff <= 90:
				bucket = "61-90"
			else:
				bucket = "90+"
		else:
			is_ovd = False
			ovd_days = 0
			bucket = "not_due"
			total_current += amt

		total_outstanding += amt
		aging_totals[bucket] += amt

		cust_id = r["customer"]
		if cust_id not in customer_groups:
			customer_groups[cust_id] = {
				"customer": cust_id,
				"customer_name": r["customer_name"],
				"territory": r.get("territory") or "General",
				"sales_person_name": r["sales_person_name"],
				"total_outstanding": 0.0,
				"total_overdue": 0.0,
				"total_current": 0.0,
				"max_overdue_days": 0,
				"oldest_due_date": str(due),
				"invoices": [],
				"has_bucket": set(),
			}

		cg = customer_groups[cust_id]
		cg["total_outstanding"] += amt
		if is_ovd:
			cg["total_overdue"] += amt
			cg["max_overdue_days"] = max(cg["max_overdue_days"], ovd_days)
		else:
			cg["total_current"] += amt

		cg["has_bucket"].add(bucket)

		cg["invoices"].append({
			"name": r["invoice_name"],
			"posting_date": r["posting_date"],
			"due_date": r["due_date"],
			"grand_total": r["allocated_grand_total"],
			"outstanding_amount": amt,
			"is_overdue": is_ovd,
			"overdue_days": ovd_days,
			"aging_bucket": bucket,
		})

	# Pre-fetch contact numbers for customers with outstanding
	all_cust_ids = list(customer_groups.keys())
	contact_map = {}
	if all_cust_ids:
		cust_info = frappe.get_all(
			"Customer",
			filters={"name": ["in", all_cust_ids]},
			fields=["name", "mobile_no", "customer_primary_contact"],
		)
		for c in cust_info:
			contact_map[c.name] = c.get("mobile_no")

		# If missing mobile_no, check linked primary contact
		missing_contacts = [c.customer_primary_contact for c in cust_info if not c.get("mobile_no") and c.get("customer_primary_contact")]
		if missing_contacts:
			contacts = frappe.get_all(
				"Contact",
				filters={"name": ["in", missing_contacts]},
				fields=["name", "mobile_no", "phone"],
			)
			c_dict = {cn.name: (cn.get("mobile_no") or cn.get("phone")) for cn in contacts}
			for c in cust_info:
				if not contact_map.get(c.name) and c.get("customer_primary_contact") in c_dict:
					contact_map[c.name] = c_dict[c.customer_primary_contact]

	# Build customer list and filter
	customer_list = []
	for cust_id, cg in customer_groups.items():
		cg["mobile_no"] = contact_map.get(cust_id) or ""
		cg["invoices_count"] = len(cg["invoices"])
		cg["total_outstanding"] = round(cg["total_outstanding"], 2)
		cg["total_overdue"] = round(cg["total_overdue"], 2)
		cg["total_current"] = round(cg["total_current"], 2)

		# Filter 1: Status Filter
		if status_filter in ("overdue", "Overdue") and cg["total_overdue"] <= 0:
			continue
		if status_filter in ("current", "Current", "not_due") and cg["total_current"] <= 0:
			continue

		# Filter 2: Aging Bucket
		if aging_bucket and aging_bucket not in ("all", "All", ""):
			if aging_bucket not in cg["has_bucket"]:
				continue

		# Filter 3: Search Term
		if search_term and search_term.strip():
			st = search_term.strip().lower()
			name_match = (st in cust_id.lower()) or (st in (cg["customer_name"] or "").lower())
			inv_match = any(st in inv["name"].lower() for inv in cg["invoices"])
			if not (name_match or inv_match):
				continue

		# Remove temporary set before serialization
		cg.pop("has_bucket", None)
		customer_list.append(cg)

	# Sorting
	if sort_by == "overdue_desc":
		customer_list.sort(key=lambda c: (-c["total_overdue"], -c["max_overdue_days"], -c["total_outstanding"]))
	elif sort_by == "customer_asc":
		customer_list.sort(key=lambda c: (c["customer_name"] or "").lower())
	else:
		customer_list.sort(key=lambda c: (-c["total_outstanding"], -c["total_overdue"]))

	# Pagination
	limit = max(1, min(int(limit or 50), 500))
	start = max(0, int(limit_start or 0))
	paginated_customers = customer_list[start : start + limit]

	return {
		"is_supervisor": is_supervisor,
		"selected_sales_person": sales_person or "all",
		"status_filter": status_filter or "all",
		"aging_bucket": aging_bucket or "all",
		"summary": {
			"total_outstanding": round(total_outstanding, 2),
			"total_overdue": round(total_overdue, 2),
			"total_current": round(total_current, 2),
			"total_customers_count": len(customer_list),
			"aging": {
				"not_due": round(aging_totals["not_due"], 2),
				"days_1_30": round(aging_totals["1-30"], 2),
				"days_31_60": round(aging_totals["31-60"], 2),
				"days_61_90": round(aging_totals["61-90"], 2),
				"days_90_plus": round(aging_totals["90+"], 2),
			},
		},
		"team_members": team_members,
		"customers": paginated_customers,
		"total_customers": len(customer_list),
		"has_more": len(customer_list) > (start + limit),
	}









