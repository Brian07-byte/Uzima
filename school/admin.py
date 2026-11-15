
from django.contrib import admin

from .models import (
    AcademicYear,
    Semester,
    Course,
    CourseUnit,
    CourseUnitOffering,
)


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "start_date",
        "end_date",
        "is_current",
        "is_active",
    )

    list_filter = ("is_current", "is_active")
    search_fields = ("name",)
    ordering = ("-start_date",)


@admin.register(Semester)
class SemesterAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "academic_year",
        "semester_number",
        "start_date",
        "end_date",
        "is_current",
        "is_active",
    )

    list_filter = (
        "academic_year",
        "is_current",
        "is_active",
    )

    search_fields = ("name", "academic_year__name")
    ordering = ("academic_year", "semester_number")


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "name",
        "duration_years",
        "is_active",
    )

    list_filter = ("is_active", "duration_years")
    search_fields = ("code", "name")


@admin.register(CourseUnit)
class CourseUnitAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "name",
        "credit_hours",
        "is_active",
    )

    list_filter = ("is_active",)
    search_fields = ("code", "name")


@admin.register(CourseUnitOffering)
class CourseUnitOfferingAdmin(admin.ModelAdmin):
    list_display = (
        "course",
        "course_unit",
        "academic_year",
        "semester",
        "study_year",
        "is_active",
    )

    list_filter = (
        "course",
        "academic_year",
        "semester",
        "study_year",
        "is_active",
    )

    search_fields = (
        "course__code",
        "course__name",
        "course_unit__code",
        "course_unit__name",
    )
