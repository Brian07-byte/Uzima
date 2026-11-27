from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.views.generic import (
    CreateView,
    DeleteView,
    ListView,
    TemplateView,
    UpdateView,
)

from finance.models import FeeStructure
from finance.services import sync_fee_structures

from .forms import (
    AcademicYearForm,
    CourseForm,
    CourseUnitForm,
    CourseUnitOfferingForm,
    SemesterForm,
)
from .models import (
    AcademicYear,
    Course,
    CourseUnit,
    CourseUnitOffering,
    Semester,
)


class SchoolAdminRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """
    Allows only administrators to manage School records.
    """

    def test_func(self):
        user = self.request.user

        return (
            user.is_superuser
            or getattr(user, "role", None) == "ADMIN"
        )

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            messages.error(
                self.request,
                "You do not have permission to access School management."
            )

        return super().handle_no_permission()


class SchoolDashboardView(
    SchoolAdminRequiredMixin,
    TemplateView
):
    template_name = "school/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        fee_structures = FeeStructure.objects.select_related(
            "course",
            "academic_year",
            "semester",
        ).order_by(
            "course__name",
            "study_year",
            "-academic_year__name",
            "semester__semester_number",
        )

        context.update({
            "academic_year_count": AcademicYear.objects.count(),
            "semester_count": Semester.objects.count(),
            "course_count": Course.objects.count(),
            "course_unit_count": CourseUnit.objects.count(),
            "offering_count": CourseUnitOffering.objects.count(),
            "fee_structure_count": FeeStructure.objects.count(),
            "active_fee_structure_count": FeeStructure.objects.filter(
                is_active=True
            ).count(),
            "courses": Course.objects.filter(is_active=True).order_by("name"),
            "fee_structures": fee_structures,
            "current_academic_year": AcademicYear.objects.filter(
                is_current=True
            ).first(),
            "current_semester": Semester.objects.filter(
                is_current=True
            ).first(),
        })

        return context


class SchoolListView(
    SchoolAdminRequiredMixin,
    ListView
):
    template_name = "school/object_list.html"
    paginate_by = 20
    page_title = ""
    create_url = ""
    table_headers = []

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context.update({
            "page_title": self.page_title,
            "create_url": self.create_url,
            "table_headers": self.table_headers,
            "table_rows": [
                self.make_row(obj)
                for obj in context["object_list"]
            ],
        })

        return context

    def make_row(self, obj):
        raise NotImplementedError(
            "Each School list must define make_row()."
        )


class AcademicYearListView(SchoolListView):
    model = AcademicYear
    page_title = "Academic Years"
    create_url = "school:academic_year_create"
    table_headers = [
        "Academic Year",
        "Start Date",
        "End Date",
        "Current",
        "Status",
    ]

    def make_row(self, obj):
        return {
            "cells": [
                obj.name,
                obj.start_date.strftime("%d %b %Y"),
                obj.end_date.strftime("%d %b %Y"),
                "Yes" if obj.is_current else "No",
                "Active" if obj.is_active else "Inactive",
            ],
            "edit_url": "school:academic_year_update",
            "delete_url": "school:academic_year_delete",
            "pk": obj.pk,
        }


class SemesterListView(SchoolListView):
    model = Semester
    page_title = "Semesters"
    create_url = "school:semester_create"
    table_headers = [
        "Semester",
        "Academic Year",
        "Number",
        "Start Date",
        "End Date",
        "Status",
    ]

    def make_row(self, obj):
        return {
            "cells": [
                obj.name,
                obj.academic_year.name,
                obj.semester_number,
                obj.start_date.strftime("%d %b %Y"),
                obj.end_date.strftime("%d %b %Y"),
                "Active" if obj.is_active else "Inactive",
            ],
            "edit_url": "school:semester_update",
            "delete_url": "school:semester_delete",
            "pk": obj.pk,
        }


class CourseListView(SchoolListView):
    model = Course
    page_title = "Courses"
    create_url = "school:course_create"
    table_headers = [
        "Code",
        "Course Name",
        "Duration",
        "Status",
    ]

    def make_row(self, obj):
        return {
            "cells": [
                obj.code,
                obj.name,
                f"{obj.duration_years} year(s)",
                "Active" if obj.is_active else "Inactive",
            ],
            "edit_url": "school:course_update",
            "delete_url": "school:course_delete",
            "pk": obj.pk,
        }


class CourseUnitListView(SchoolListView):
    model = CourseUnit
    page_title = "Course Units"
    create_url = "school:course_unit_create"
    table_headers = [
        "Code",
        "Course Unit",
        "Credit Hours",
        "Status",
    ]

    def make_row(self, obj):
        return {
            "cells": [
                obj.code,
                obj.name,
                obj.credit_hours,
                "Active" if obj.is_active else "Inactive",
            ],
            "edit_url": "school:course_unit_update",
            "delete_url": "school:course_unit_delete",
            "pk": obj.pk,
        }


class CourseUnitOfferingListView(SchoolListView):
    model = CourseUnitOffering
    page_title = "Course Unit Offerings"
    create_url = "school:offering_create"
    table_headers = [
        "Course",
        "Course Unit",
        "Academic Year",
        "Semester",
        "Study Year",
        "Planned Lessons",
        "Status",
    ]

    def get_queryset(self):
        return super().get_queryset().select_related(
            "course",
            "course_unit",
            "academic_year",
            "semester",
        )

    def make_row(self, obj):
        return {
            "cells": [
                obj.course.name,
                obj.course_unit.name,
                obj.academic_year.name,
                obj.semester.name,
                obj.study_year,
                obj.planned_lessons,
                "Active" if obj.is_active else "Inactive",
            ],
            "edit_url": "school:offering_update",
            "delete_url": "school:offering_delete",
            "pk": obj.pk,
        }


class FeeSyncMixinView:
    """
    Runs sync_fee_structures() after saving Course, AcademicYear, or Semester
    forms that include sync_fees.
    """

    def sync_fees_if_requested(self, form, obj):
        if not form.cleaned_data.get("sync_fees"):
            return

        kwargs = {
            "created_by": self.request.user,
            "default_amount": form.cleaned_data["default_fee_amount"],
            "update_existing_amount": form.cleaned_data.get(
                "overwrite_existing_fees", False
            ),
        }

        if isinstance(obj, Course):
            kwargs["courses"] = [obj]
        elif isinstance(obj, AcademicYear):
            kwargs["academic_year"] = obj
        elif isinstance(obj, Semester):
            kwargs["semesters"] = [obj]

        result = sync_fee_structures(**kwargs)
        messages.info(
            self.request,
            f"Fee structures synced: {result['created']} created, "
            f"{result['updated']} updated.",
        )


class SchoolCreateView(
    FeeSyncMixinView,
    SchoolAdminRequiredMixin,
    CreateView
):
    template_name = "school/object_form.html"
    page_title = ""
    list_url = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context.update({
            "page_title": self.page_title,
            "list_url": self.list_url,
            "submit_label": "Save Record",
            "form_heading": f"Create {self.page_title}",
        })

        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        self.sync_fees_if_requested(form, self.object)
        messages.success(
            self.request,
            f"{self.page_title} was created successfully."
        )
        return response


class SchoolUpdateView(
    FeeSyncMixinView,
    SchoolAdminRequiredMixin,
    UpdateView
):
    template_name = "school/object_form.html"
    page_title = ""
    list_url = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context.update({
            "page_title": self.page_title,
            "list_url": self.list_url,
            "submit_label": "Save Changes",
            "form_heading": f"Update {self.page_title}",
        })

        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        self.sync_fees_if_requested(form, self.object)
        messages.success(
            self.request,
            f"{self.page_title} was updated successfully."
        )
        return response


class SchoolDeleteView(
    SchoolAdminRequiredMixin,
    DeleteView
):
    template_name = "school/object_confirm_delete.html"
    page_title = ""
    list_url = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context.update({
            "page_title": self.page_title,
            "list_url": self.list_url,
        })

        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()

        try:
            self.object.delete()

        except ProtectedError:
            messages.error(
                request,
                "This record cannot be deleted because other records "
                "depend on it. Deactivate it instead."
            )

            return HttpResponseRedirect(
                reverse_lazy(self.list_url)
            )

        messages.success(
            request,
            f"{self.page_title} was deleted successfully."
        )

        return HttpResponseRedirect(
            reverse_lazy(self.list_url)
        )


# ==========================================================
# ACADEMIC YEARS
# ==========================================================

class AcademicYearCreateView(SchoolCreateView):
    model = AcademicYear
    form_class = AcademicYearForm
    success_url = reverse_lazy("school:academic_year_list")
    page_title = "Academic Year"
    list_url = "school:academic_year_list"


class AcademicYearUpdateView(SchoolUpdateView):
    model = AcademicYear
    form_class = AcademicYearForm
    success_url = reverse_lazy("school:academic_year_list")
    page_title = "Academic Year"
    list_url = "school:academic_year_list"


class AcademicYearDeleteView(SchoolDeleteView):
    model = AcademicYear
    success_url = reverse_lazy("school:academic_year_list")
    page_title = "Academic Year"
    list_url = "school:academic_year_list"


# ==========================================================
# SEMESTERS
# ==========================================================

class SemesterCreateView(SchoolCreateView):
    model = Semester
    form_class = SemesterForm
    success_url = reverse_lazy("school:semester_list")
    page_title = "Semester"
    list_url = "school:semester_list"


class SemesterUpdateView(SchoolUpdateView):
    model = Semester
    form_class = SemesterForm
    success_url = reverse_lazy("school:semester_list")
    page_title = "Semester"
    list_url = "school:semester_list"


class SemesterDeleteView(SchoolDeleteView):
    model = Semester
    success_url = reverse_lazy("school:semester_list")
    page_title = "Semester"
    list_url = "school:semester_list"


# ==========================================================
# COURSES
# ==========================================================

class CourseCreateView(SchoolCreateView):
    model = Course
    form_class = CourseForm
    success_url = reverse_lazy("school:course_list")
    page_title = "Course"
    list_url = "school:course_list"


class CourseUpdateView(SchoolUpdateView):
    model = Course
    form_class = CourseForm
    success_url = reverse_lazy("school:course_list")
    page_title = "Course"
    list_url = "school:course_list"


class CourseDeleteView(SchoolDeleteView):
    model = Course
    success_url = reverse_lazy("school:course_list")
    page_title = "Course"
    list_url = "school:course_list"


# ==========================================================
# COURSE UNITS
# ==========================================================

class CourseUnitCreateView(SchoolCreateView):
    model = CourseUnit
    form_class = CourseUnitForm
    success_url = reverse_lazy("school:course_unit_list")
    page_title = "Course Unit"
    list_url = "school:course_unit_list"


class CourseUnitUpdateView(SchoolUpdateView):
    model = CourseUnit
    form_class = CourseUnitForm
    success_url = reverse_lazy("school:course_unit_list")
    page_title = "Course Unit"
    list_url = "school:course_unit_list"


class CourseUnitDeleteView(SchoolDeleteView):
    model = CourseUnit
    success_url = reverse_lazy("school:course_unit_list")
    page_title = "Course Unit"
    list_url = "school:course_unit_list"


# ==========================================================
# COURSE UNIT OFFERINGS
# ==========================================================

class OfferingCreateView(SchoolCreateView):
    model = CourseUnitOffering
    form_class = CourseUnitOfferingForm
    success_url = reverse_lazy("school:offering_list")
    page_title = "Course Unit Offering"
    list_url = "school:offering_list"


class OfferingUpdateView(SchoolUpdateView):
    model = CourseUnitOffering
    form_class = CourseUnitOfferingForm
    success_url = reverse_lazy("school:offering_list")
    page_title = "Course Unit Offering"
    list_url = "school:offering_list"


class OfferingDeleteView(SchoolDeleteView):
    model = CourseUnitOffering
    success_url = reverse_lazy("school:offering_list")
    page_title = "Course Unit Offering"
    list_url = "school:offering_list"