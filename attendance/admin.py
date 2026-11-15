
from django.contrib import admin

from .models import AttendanceRecord, AttendanceSession


class AttendanceRecordInline(admin.TabularInline):
    model = AttendanceRecord
    extra = 0
    readonly_fields = ("recorded_at", "updated_at")


@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = (
        "offering",
        "teacher",
        "session_date",
        "lesson_number",
        "status",
    )
    list_filter = (
        "status",
        "session_date",
        "offering__academic_year",
        "offering__semester",
    )
    search_fields = (
        "offering__course_unit__name",
        "offering__course_unit__code",
        "teacher__employee_number",
        "teacher__user__first_name",
        "teacher__user__last_name",
    )
    readonly_fields = ("created_at", "updated_at")
    inlines = [AttendanceRecordInline]


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = (
        "unit_enrollment",
        "session",
        "status",
        "recorded_at",
    )
    list_filter = (
        "status",
        "session__session_date",
        "session__offering",
    )
    search_fields = (
        "unit_enrollment__student__admission_number",
        "unit_enrollment__student__user__first_name",
        "unit_enrollment__student__user__last_name",
        "session__offering__course_unit__name",
    )
    readonly_fields = ("recorded_at", "updated_at")
