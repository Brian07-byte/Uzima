from django.contrib import admin
from .models import PredictionModelVersion, RiskPrediction, RiskIntervention


@admin.register(PredictionModelVersion)
class PredictionModelVersionAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "version",
        "algorithm",
        "status",
        "training_records",
        "trained_at",
        "created_at",
    )
    list_filter = ("status", "algorithm", "trained_at")
    search_fields = ("name", "version", "algorithm", "description")
    readonly_fields = ("created_at",)
    ordering = ("-created_at",)


@admin.register(RiskPrediction)
class RiskPredictionAdmin(admin.ModelAdmin):
    list_display = (
        "get_student",
        "get_course_unit",
        "risk_level",
        "risk_probability",
        "prediction_method",
        "model_version",
        "generated_at",
    )
    list_filter = (
        "risk_level",
        "prediction_method",
        "model_version",
        "generated_at",
    )
    search_fields = (
        "unit_enrollment__student__admission_number",
        "unit_enrollment__offering__course_unit__name",
        "recommendation",
    )
    readonly_fields = ("generated_at",)
    ordering = ("-generated_at",)
    autocomplete_fields = ("model_version",)

    @admin.display(description="Student Admission No.", ordering="unit_enrollment__student__admission_number")
    def get_student(self, obj):
        return obj.unit_enrollment.student.admission_number

    @admin.display(description="Course Unit", ordering="unit_enrollment__offering__course_unit__name")
    def get_course_unit(self, obj):
        return obj.unit_enrollment.offering.course_unit.name


@admin.register(RiskIntervention)
class RiskInterventionAdmin(admin.ModelAdmin):
    list_display = (
        "get_student",
        "action",
        "status",
        "follow_up_date",
        "created_by",
        "created_at",
    )
    list_filter = ("action", "status", "follow_up_date", "created_at")
    search_fields = (
        "prediction__unit_enrollment__student__admission_number",
        "notes",
    )
    readonly_fields = ("created_at", "updated_at")
    ordering = ("-created_at",)

    @admin.display(description="Student Admission No.", ordering="prediction__unit_enrollment__student__admission_number")
    def get_student(self, obj):
        return obj.prediction.unit_enrollment.student.admission_number
