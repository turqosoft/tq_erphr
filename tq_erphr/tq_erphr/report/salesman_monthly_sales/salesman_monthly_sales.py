import frappe
from frappe import _
from frappe.utils import getdate
from calendar import month_name
from dateutil.relativedelta import relativedelta

def execute(filters=None):
    if not filters.get('sales_person'):
        frappe.throw(_("Sales Person is required."))

    period = filters.get("period")
    from_date = getdate(filters.get("from_date")) if filters.get("from_date") else None
    to_date = getdate(filters.get("to_date")) if filters.get("to_date") else None
    fiscal_year = filters.get("fiscal_year")

    # Handle period logic
    if period == "yearly":
        if not fiscal_year:
            frappe.throw(_("Fiscal Year is required for Yearly reports."))
        months, start_date, end_date = get_fiscal_months(fiscal_year)
    else:
        if not from_date or not to_date:
            frappe.throw(_("Please select From Date and To Date for this period."))
        months = get_month_list(from_date, to_date)
        start_date = from_date
        end_date = to_date

    columns = get_columns(months)
    data = get_data(filters, months, start_date, end_date)
    return columns, data

def get_columns(months):
    columns = [
        {"label": _("Customer"), "fieldname": "customer", "fieldtype": "Data", "width": 180},
        {"label": _("Sales Person"), "fieldname": "sales_person", "fieldtype": "Data", "width": 150},
    ]

    for month in months:
        columns.append({
            "label": _(month),
            "fieldname": month.lower(),
            "fieldtype": "Currency",
            "width": 100
        })

    columns.append({"label": _("Total"), "fieldname": "total", "fieldtype": "Currency", "width": 120})
    columns.append({"label": _("Average"), "fieldname": "average", "fieldtype": "Currency", "width": 120})

    return columns

# def get_data(filters, months, start_date, end_date):
#     brand = filters.get("brand")
#     sales_person = filters.get("sales_person")

#     conditions = """
#         si.docstatus = 1 AND si.posting_date BETWEEN %s AND %s AND st.sales_person = %s
#     """
#     values = [start_date, end_date, sales_person]

#     if brand:
#         conditions += " AND sii.brand = %s"
#         values.append(brand)

def get_data(filters, months, start_date, end_date):
    brand = filters.get("brand")
    sales_person = filters.get("sales_person")
    item_group = filters.get("item_group")

    conditions = """
        si.docstatus = 1
        AND si.posting_date BETWEEN %s AND %s
        AND st.sales_person = %s
    """
    values = [start_date, end_date, sales_person]

    if brand:
        conditions += " AND sii.brand = %s"
        values.append(brand)

    if item_group:
        lft, rgt = frappe.db.get_value(
            "Item Group",
            item_group,
            ["lft", "rgt"]
        )

        conditions += """
            AND sii.item_code IN (
                SELECT name
                FROM `tabItem`
                WHERE item_group IN (
                    SELECT name
                    FROM `tabItem Group`
                    WHERE lft >= %s AND rgt <= %s
                )
            )
        """
        values.extend([lft, rgt])

    invoices = frappe.db.sql(f"""
        SELECT 
            si.customer,
            st.sales_person,
            si.posting_date,
            sii.net_amount
        FROM 
            `tabSales Invoice` si
        JOIN `tabSales Invoice Item` sii ON si.name = sii.parent
        JOIN `tabSales Team` st ON st.parent = si.name
        WHERE {conditions}
    """, tuple(values), as_dict=True)

    result = {}
    for row in invoices:
        key = f"{row.customer}::{row.sales_person}"
        month = month_name[getdate(row.posting_date).month]

        if key not in result:
            result[key] = {
                "customer": row.customer,
                "sales_person": row.sales_person,
            }
            for m in months:
                result[key][m.lower()] = 0.0

        if month in months:
            result[key][month.lower()] += row.net_amount

    # Calculate totals and average
    for entry in result.values():
        total = sum(entry[month.lower()] for month in months)
        entry["total"] = total
        entry["average"] = total / len(months) if months else 0.0

    return list(result.values())

def get_fiscal_months(fiscal_year):
    start_date, end_date = frappe.get_cached_value("Fiscal Year", fiscal_year, ["year_start_date", "year_end_date"])
    start_date = getdate(start_date)
    end_date = getdate(end_date)
    return get_month_list(start_date, end_date), start_date, end_date

def get_month_list(start_date, end_date):
    months = []
    current = start_date
    while current <= end_date:
        month = month_name[current.month]
        if month not in months:
            months.append(month)
        current += relativedelta(months=1)
    return months
