import csv
import json
from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
)

from school.models import AcademicYear, Course, Semester
from .access import (
    REPORT_CATEGORIES,
    can_access_report_category,
    get_allowed_report_categories,
)
from .services import build_report


def _filters(request):
    start = parse_date(request.GET.get("start_date", "").strip())
    end = parse_date(request.GET.get("end_date", "").strip())
    if start and end and start > end:
        start, end = end, start
    def numeric_id(name):
        value = request.GET.get(name, "").strip()
        return value if value.isdigit() and len(value) <= 10 else ""

    status = request.GET.get("status", "").strip().upper()
    if status not in {"ACTIVE", "COMPLETED", "SUSPENDED", "WITHDRAWN", "INACTIVE"}:
        status = ""

    return {
        "course": numeric_id("course"),
        "academic_year": numeric_id("academic_year"),
        "semester": numeric_id("semester"),
        "start_date": start,
        "end_date": end,
        "status": status,
    }


def _report_context(request, category):
    if category not in REPORT_CATEGORIES:
        raise Http404("Report category not found.")
    if not can_access_report_category(request.user, category):
        raise Http404("Report category not found.")

    filters = _filters(request)
    data = build_report(category, request.user, filters)
    definition = REPORT_CATEGORIES[category]
    filter_summary = []
    if filters["course"]:
        value = Course.objects.filter(pk=filters["course"]).values_list("code", flat=True).first()
        if value:
            filter_summary.append(f"Course: {value}")
    if filters["academic_year"]:
        value = AcademicYear.objects.filter(pk=filters["academic_year"]).values_list("name", flat=True).first()
        if value:
            filter_summary.append(f"Academic year: {value}")
    if filters["semester"]:
        value = Semester.objects.filter(pk=filters["semester"]).values_list("name", flat=True).first()
        if value:
            filter_summary.append(f"Semester: {value}")
    if filters["start_date"]:
        filter_summary.append(f"From: {filters['start_date']}")
    if filters["end_date"]:
        filter_summary.append(f"To: {filters['end_date']}")
    if filters["status"]:
        filter_summary.append(f"Status: {filters['status'].title()}")

    return {
        "category_key": category,
        "category": definition,
        "report": data,
        "chart_json": json.dumps(data.get("chart", {}), default=str),
        "filters": filters,
        "filter_summary": filter_summary or ["All available records within your access scope"],
        "courses": Course.objects.filter(is_active=True).order_by("name"),
        "academic_years": AcademicYear.objects.order_by("-start_date"),
        "semesters": Semester.objects.select_related("academic_year").order_by(
            "-academic_year__start_date", "semester_number"
        ),
        "is_admin": request.user.is_superuser or request.user.role == "ADMIN",
        "generated_at": timezone.localtime(),
        "result_limit_note": "",
    }


@login_required
@never_cache
@require_GET
def dashboard(request):
    return render(
        request,
        "reports/dashboard.html",
        {
            "categories": get_allowed_report_categories(request.user),
            "is_admin": request.user.is_superuser or request.user.role == "ADMIN",
            "generated_at": timezone.localtime(),
        },
    )


@login_required
@never_cache
@require_GET
def report_detail(request, category):
    context = _report_context(request, category)
    return render(request, "reports/report_detail.html", context)


def _safe_csv_cell(value):
    value = "" if value is None else str(value)
    if value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@login_required
@never_cache
@require_GET
def report_csv(request, category):
    context = _report_context(request, category)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="uzima_{category}_report_{timezone.localdate()}.csv"'
    )
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow([context["category"]["title"]])
    writer.writerow([f"Generated: {context['generated_at']}"])
    writer.writerow(["Applied filters: " + "; ".join(context["filter_summary"])])
    writer.writerow([])
    writer.writerow(["Summary"])
    for label, value in context["report"]["stats"]:
        writer.writerow([_safe_csv_cell(label), _safe_csv_cell(value)])
    writer.writerow([])
    writer.writerow([_safe_csv_cell(x) for x in context["report"]["columns"]])
    for row in context["report"]["rows"]:
        writer.writerow([_safe_csv_cell(x) for x in row])
    return response


@login_required
@never_cache
@require_GET
def report_excel(request, category):
    context = _report_context(request, category)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Uzima Report"

    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, len(context["report"]["columns"])))
    title_cell = sheet.cell(1, 1, f"UZIMA | {context['category']['title'].upper()}")
    title_cell.font = Font(bold=True, size=15, color="FFFFFF")
    title_cell.fill = PatternFill("solid", fgColor="174EA6")
    title_cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 28

    sheet.cell(2, 1, f"Generated: {context['generated_at'].strftime('%d %b %Y %H:%M')}")
    sheet.cell(3, 1, "Filters: " + "; ".join(context["filter_summary"]))
    sheet.cell(5, 1, "SUMMARY")
    sheet.cell(5, 1).font = Font(bold=True, color="174EA6")

    summary_row = 6
    for label, value in context["report"]["stats"]:
        sheet.cell(summary_row, 1, str(label)).font = Font(bold=True)
        sheet.cell(summary_row, 2, str(value))
        summary_row += 1

    header_row = summary_row + 1
    for column_index, label in enumerate(context["report"]["columns"], start=1):
        cell = sheet.cell(header_row, column_index, str(label))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="174EA6")
        cell.alignment = Alignment(wrap_text=True, vertical="center")

    for row_index, row in enumerate(context["report"]["rows"], start=header_row + 1):
        for column_index, value in enumerate(row, start=1):
            cell = sheet.cell(
                row_index,
                column_index,
                _safe_csv_cell(value),
            )
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if row_index % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F3F6FA")

    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.auto_filter.ref = (
        f"A{header_row}:{get_column_letter(len(context['report']['columns']))}"
        f"{max(header_row, sheet.max_row)}"
    )
    for column_index in range(1, len(context["report"]["columns"]) + 1):
        values = [
            str(sheet.cell(row, column_index).value or "")
            for row in range(header_row, min(sheet.max_row, header_row + 100) + 1)
        ]
        width = min(max(max((len(value) for value in values), default=10) + 2, 12), 34)
        sheet.column_dimensions[get_column_letter(column_index)].width = width

    output = BytesIO()
    workbook.save(output)
    response = HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="uzima_{category}_report_{timezone.localdate()}.xlsx"'
    )
    return response


@login_required
@never_cache
@require_GET
def report_pdf(request, category):
    context = _report_context(request, category)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=context["category"]["title"],
        author="Uzima School Management System",
    )
    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    subtitle_style = ParagraphStyle(
        "UzimaSubtitle", parent=styles["Normal"], alignment=TA_CENTER,
        textColor=colors.HexColor("#64748b"), fontSize=8, leading=11,
    )
    cell_style = ParagraphStyle(
        "UzimaCell", parent=styles["BodyText"], fontSize=6.5, leading=8,
        wordWrap="CJK",
    )
    story = [
        Paragraph("UZIMA SCHOOL MANAGEMENT SYSTEM", subtitle_style),
        Spacer(1, 3 * mm),
        Paragraph(context["category"]["title"], title_style),
        Paragraph(
            f"Generated {context['generated_at'].strftime('%d %b %Y, %H:%M')}",
            subtitle_style,
        ),
        Paragraph(
            "Filters: " + " | ".join(context["filter_summary"]),
            subtitle_style,
        ),
        Spacer(1, 5 * mm),
    ]
    summary_data = [[
        Paragraph(f"<b>{label}</b><br/>{value}", cell_style)
        for label, value in context["report"]["stats"]
    ]]
    summary = Table(summary_data, hAlign="LEFT")
    summary.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eef4ff")),
        ("BOX", (0, 0), (-1, -1), .5, colors.HexColor("#d7e3f4")),
        ("INNERGRID", (0, 0), (-1, -1), .3, colors.HexColor("#d7e3f4")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([summary, Spacer(1, 6 * mm)])

    headers = [Paragraph(f"<b>{str(x)}</b>", cell_style) for x in context["report"]["columns"]]
    table_data = [headers]
    for row in context["report"]["rows"]:
        table_data.append([
            Paragraph(str(value if value is not None else "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), cell_style)
            for value in row
        ])
    if len(table_data) == 1:
        table_data.append([Paragraph("No records found for the selected filters.", cell_style)] + [""] * (len(headers) - 1))

    available_width = landscape(A4)[0] - 24 * mm
    col_width = available_width / max(len(headers), 1)
    table = Table(table_data, repeatRows=1, colWidths=[col_width] * len(headers))
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#174ea6")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fc")]),
        ("GRID", (0, 0), (-1, -1), .25, colors.HexColor("#dce3ec")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(12 * mm, 8 * mm, "Confidential • Generated by Uzima")
        canvas.drawRightString(landscape(A4)[0] - 12 * mm, 8 * mm, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="uzima_{category}_report_{timezone.localdate()}.pdf"'
    )
    return response


