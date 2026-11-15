from django.contrib import admin

from .models import FeeInvoice, FeeStructure, FinancialTransaction


@admin.register(FeeStructure)
class FeeStructureAdmin(admin.ModelAdmin):
    list_display = (
        "course",
        "academic_year",
        "semester",
        "study_year",
        "amount",
        "is_active",
    )
    list_filter = (
        "academic_year",
        "semester",
        "course",
        "is_active",
    )
    search_fields = ("course__name",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(FeeInvoice)
class FeeInvoiceAdmin(admin.ModelAdmin):
    list_display = (
        "invoice_number",
        "student",
        "fee_structure",
        "amount",
        "status",
        "issued_at",
    )
    list_filter = (
        "status",
        "fee_structure__academic_year",
        "fee_structure__semester",
        "fee_structure__course",
    )
    search_fields = (
        "invoice_number",
        "student__admission_number",
        "student__user__first_name",
        "student__user__last_name",
    )
    readonly_fields = ("invoice_number", "issued_at")


@admin.register(FinancialTransaction)
class FinancialTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "reference",
        "student",
        "invoice",
        "transaction_type",
        "debit",
        "credit",
        "status",
        "transaction_date",
    )
    list_filter = (
        "transaction_type",
        "status",
        "payment_method",
        "academic_year",
        "semester",
    )
    search_fields = (
        "reference",
        "payment_reference",
        "student__admission_number",
        "student__user__first_name",
        "student__user__last_name",
        "invoice__invoice_number",
    )
    readonly_fields = (
        "reference",
        "transaction_date",
        "confirmed_at",
    )