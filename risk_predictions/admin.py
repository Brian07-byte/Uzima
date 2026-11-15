from django.contrib import admin

from .models import (
    PredictionModelVersion,
    RiskIntervention,
    RiskPrediction,
)


@admin.register(PredictionModelVersion)
class PredictionModelVersionAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "version",
        "algorithm",
        "training_records",
        "is_active",
        "created_at",
    )

    list_filter = (
        "is_active",
        "algorithm",
    )

    search_fields = (
        "name",
        "version",
        "algorithm",
    )

    readonly_fields = ("created_at",)


@admin.register(RiskPrediction)
class RiskPredictionAdmin(admin.ModelAdmin):
    list_display = (
        "unit_enrollment",
        "risk_level",
        "risk_probability",
        "prediction_method",
        "generated_at",
    )

    list_filter = (
        "risk_level",
        "prediction_method",
        "generated_at",
    )

    search_fields = (
        "unit_enrollment__student__admission_number",
        "unit_enrollment__student__user__first_name",
        "unit_enrollment__student__user__last_name",
        "unit_enrollment__offering__course_unit__name",
    )

    readonly_fields = ("generated_at",)


@admin.register(RiskIntervention)
class RiskInterventionAdmin(admin.ModelAdmin):
    list_display = (
        "prediction",
        "action",
        "status",
        "created_by",
        "follow_up_date",
        "created_at",
    )

    list_filter = (
        "action",
        "status",
        "created_at",
    )

    search_fields = (
        "prediction__unit_enrollment__student__admission_number",
        "created_by__username",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )