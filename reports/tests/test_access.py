from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from reports.access import (
    REPORT_CATEGORIES,
    can_access_report_category,
    get_allowed_report_categories,
)


User = get_user_model()


class ReportAccessTests(TestCase):
    def make_user(self, role, is_superuser=False):
        return User.objects.create_user(
            username=f"{role.lower()}_{'root' if is_superuser else 'user'}",
            email=f"{role.lower()}_{'root' if is_superuser else 'user'}@example.com",
            password="Test-password-123!",
            role=role,
            is_superuser=is_superuser,
        )

    def test_admin_can_access_all_categories(self):
        admin = self.make_user("ADMIN")
        self.assertEqual(
            {key for key, _ in get_allowed_report_categories(admin)},
            set(REPORT_CATEGORIES),
        )

    def test_superuser_can_access_all_categories(self):
        admin = self.make_user("STUDENT", is_superuser=True)
        self.assertEqual(
            {key for key, _ in get_allowed_report_categories(admin)},
            set(REPORT_CATEGORIES),
        )

    def test_finance_officer_only_sees_finance_category(self):
        finance = self.make_user("FINANCE")
        self.assertEqual(
            [key for key, _ in get_allowed_report_categories(finance)],
            ["finance"],
        )
        self.assertTrue(can_access_report_category(finance, "finance"))
        self.assertFalse(can_access_report_category(finance, "academics"))

    def test_teacher_cannot_access_finance_staff_or_institutional(self):
        teacher = self.make_user("TEACHER")
        self.assertTrue(can_access_report_category(teacher, "attendance"))
        self.assertTrue(can_access_report_category(teacher, "academics"))
        self.assertFalse(can_access_report_category(teacher, "finance"))
        self.assertFalse(can_access_report_category(teacher, "staff"))
        self.assertFalse(can_access_report_category(teacher, "institutional"))

    def test_student_only_sees_personal_report_categories(self):
        student = self.make_user("STUDENT")
        allowed = {key for key, _ in get_allowed_report_categories(student)}
        self.assertEqual(allowed, {"attendance", "academics", "finance", "risk"})
        self.assertFalse(can_access_report_category(student, "students"))

    def test_unknown_category_is_denied(self):
        admin = self.make_user("ADMIN")
        self.assertFalse(can_access_report_category(admin, "not-a-report"))

    def test_report_dashboard_requires_login(self):
        response = self.client.get(reverse("reports:dashboard"))
        self.assertEqual(response.status_code, 302)

    def test_finance_report_is_available_to_finance_officer(self):
        finance = self.make_user("FINANCE")
        self.client.force_login(finance)
        response = self.client.get(reverse("reports:detail", args=["finance"]))
        self.assertEqual(response.status_code, 200)

    def test_teacher_cannot_open_finance_report(self):
        teacher = self.make_user("TEACHER")
        self.client.force_login(teacher)
        response = self.client.get(reverse("reports:detail", args=["finance"]))
        self.assertEqual(response.status_code, 404)

    def test_student_cannot_open_staff_report(self):
        student = self.make_user("STUDENT")
        self.client.force_login(student)
        response = self.client.get(reverse("reports:detail", args=["staff"]))
        self.assertEqual(response.status_code, 404)

    def test_invalid_report_category_returns_404(self):
        admin = self.make_user("ADMIN")
        self.client.force_login(admin)
        response = self.client.get(reverse("reports:detail", args=["unknown"]))
        self.assertEqual(response.status_code, 404)

    def test_finance_officer_can_export_csv_and_pdf(self):
        finance = self.make_user("FINANCE")
        self.client.force_login(finance)

        csv_response = self.client.get(
            reverse("reports:csv", args=["finance"])
        )
        pdf_response = self.client.get(
            reverse("reports:pdf", args=["finance"])
        )
        excel_response = self.client.get(
            reverse("reports:excel", args=["finance"])
        )

        self.assertEqual(csv_response.status_code, 200)
        self.assertEqual(csv_response["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(excel_response.status_code, 200)
        self.assertEqual(
            excel_response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertTrue(excel_response.content.startswith(b"PK"))
        self.assertEqual(pdf_response.status_code, 200)
        self.assertEqual(pdf_response["Content-Type"], "application/pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))

    def test_teacher_cannot_export_finance_report(self):
        teacher = self.make_user("TEACHER")
        self.client.force_login(teacher)
        response = self.client.get(reverse("reports:csv", args=["finance"]))
        self.assertEqual(response.status_code, 404)
