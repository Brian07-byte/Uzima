REPORT_CATEGORIES = {
    "students": {
        "title": "Student Reports",
        "description": "Student register, enrolment status, course and admission information.",
        "icon": "bi-people",
        "roles": ("ADMIN", "TEACHER"),
    },
    "attendance": {
        "title": "Attendance Reports",
        "description": "Attendance by student and unit, attendance rates and absence patterns.",
        "icon": "bi-calendar-check",
        "roles": ("ADMIN", "TEACHER", "STUDENT"),
    },
    "academics": {
        "title": "Academic Reports",
        "description": "Marked assessment results and student academic performance.",
        "icon": "bi-mortarboard",
        "roles": ("ADMIN", "TEACHER", "STUDENT"),
    },
    "finance": {
        "title": "Finance Reports",
        "description": "Confirmed ledger transactions, collections, balances and invoices.",
        "icon": "bi-cash-stack",
        "roles": ("ADMIN", "FINANCE", "STUDENT"),
    },
    "staff": {
        "title": "Staff Reports",
        "description": "Teacher register, staff status and teaching workload.",
        "icon": "bi-person-badge",
        "roles": ("ADMIN",),
    },
    "risk": {
        "title": "Student Risk Reports",
        "description": "Latest risk prediction for each unit enrolment and support recommendations.",
        "icon": "bi-graph-up-arrow",
        "roles": ("ADMIN", "TEACHER", "STUDENT"),
    },
    "institutional": {
        "title": "Institutional Reports",
        "description": "Institution-wide student, staff, academic and financial indicators.",
        "icon": "bi-building",
        "roles": ("ADMIN",),
    },
}


def get_allowed_report_categories(user):
    if not user.is_authenticated:
        return []
    if user.is_superuser or getattr(user, "role", None) == "ADMIN":
        return list(REPORT_CATEGORIES.items())
    role = getattr(user, "role", None)
    return [
        (key, category)
        for key, category in REPORT_CATEGORIES.items()
        if role in category["roles"]
    ]


def can_access_report_category(user, category):
    if not user.is_authenticated:
        return False
    if user.is_superuser or getattr(user, "role", None) == "ADMIN":
        return category in REPORT_CATEGORIES
    definition = REPORT_CATEGORIES.get(category)
    return bool(definition and getattr(user, "role", None) in definition["roles"])
