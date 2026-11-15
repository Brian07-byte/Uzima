
from django.contrib import admin

from .models import Student, StudentEnrollment


class StudentEnrollmentInline(admin.TabularInline):
    model = StudentEnrollment
    extra = 0


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = (
        "admission_number",
        "get_full_name",
        "admission_date",
        "gender",
    )
    search_fields = (
        "admission_number",
        "user__first_name",
        "user__last_name",
        "user__email",
    )
    list_filter = ("gender", "admission_date")
    readonly_fields = ("created_at", "updated_at")
    inlines = [StudentEnrollmentInline]

    @admin.display(description="Student name")
    def get_full_name(self, obj):
        return obj.user.get_full_name()


@admin.register(StudentEnrollment)
class StudentEnrollmentAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "course",
        "academic_year",
        "study_year",
        "status",
        "enrollment_date",
    )
    search_fields = (
        "student__admission_number",
        "student__user__first_name",
        "student__user__last_name",
        "course__name",
    )
    list_filter = ("status", "academic_year", "course", "study_year")
