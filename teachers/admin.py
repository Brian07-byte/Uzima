
from django.contrib import admin

from .models import TeacherProfile, TeachingAssignment


class TeachingAssignmentInline(admin.TabularInline):
    model = TeachingAssignment
    extra = 1


@admin.register(TeacherProfile)
class TeacherProfileAdmin(admin.ModelAdmin):
    list_display = (
        "employee_number",
        "user",
        "qualification",
        "specialization",
        "date_joined",
        "is_active",
    )
    list_filter = ("is_active", "date_joined")
    search_fields = (
        "employee_number",
        "user__first_name",
        "user__last_name",
        "user__email",
    )
    inlines = [TeachingAssignmentInline]


@admin.register(TeachingAssignment)
class TeachingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("teacher", "offering", "assigned_at")
    list_filter = (
        "offering__academic_year",
        "offering__semester",
    )
    search_fields = (
        "teacher__employee_number",
        "teacher__user__first_name",
        "teacher__user__last_name",
        "offering__course_unit__name",
    )
