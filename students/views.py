from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.decorators.http import require_POST

from attendance.models import AttendanceRecord, AttendanceSession
from attendance.services import get_attendance_summary
from finance.models import FeeInvoice
from finance.services import get_student_balance

from .forms import StudentRegistrationForm
from .models import Student, UnitEnrollment
from .services import generate_temporary_password, register_student


class StudentAdminRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return (
            self.request.user.is_superuser
            or self.request.user.role == "ADMIN"
        )


class StudentListView(StudentAdminRequiredMixin, View):
    def get(self, request):
        students = Student.objects.select_related(
            "user"
        ).prefetch_related(
            "enrollments__course",
            "enrollments__academic_year",
        )

        search = request.GET.get("q", "").strip()

        if search:
            students = students.filter(
                admission_number__icontains=search
            ) | students.filter(
                user__first_name__icontains=search
            ) | students.filter(
                user__last_name__icontains=search
            )

        return render(
            request,
            "students/student_list.html",
            {
                "students": students.distinct(),
                "search": search,
            },
        )


class StudentRegistrationView(StudentAdminRequiredMixin, View):
    template_name = "students/student_form.html"

    def get(self, request):
        form = StudentRegistrationForm()

        return render(
            request,
            self.template_name,
            {"form": form},
        )

    def post(self, request):
        form = StudentRegistrationForm(request.POST)

        if form.is_valid():
            try:
                student, temporary_password, invoice = register_student(
                    form.cleaned_data,
                    registered_by=request.user,
                )

                request.session["student_registration_result"] = {
                    "student_id": student.pk,
                    "admission_number": student.admission_number,
                    "temporary_password": temporary_password,
                    "invoice_id": invoice.pk,
                }

                messages.success(
                    request,
                    "Student registered successfully. "
                    "The semester invoice has also been generated.",
                )

                return redirect("students:registration_success")

            except ValidationError as error:
                form.add_error(None, error)

        return render(
            request,
            self.template_name,
            {"form": form},
        )


class StudentRegistrationSuccessView(StudentAdminRequiredMixin, View):
    def get(self, request):
        result = request.session.pop(
            "student_registration_result",
            None,
        )

        if not result:
            messages.info(
                request,
                "There is no recent registration confirmation to display.",
            )
            return redirect("students:list")

        student = get_object_or_404(
            Student.objects.select_related("user"),
            pk=result["student_id"],
        )

        invoice = get_object_or_404(
            FeeInvoice.objects.select_related(
                "fee_structure__course",
                "fee_structure__academic_year",
                "fee_structure__semester",
            ),
            pk=result["invoice_id"],
            student=student,
        )

        return render(
            request,
            "students/registration_success.html",
            {
                "student": student,
                "admission_number": result["admission_number"],
                "temporary_password": result["temporary_password"],
                "invoice": invoice,
            },
        )


class StudentDetailView(StudentAdminRequiredMixin, View):
    def get(self, request, pk):
        student = get_object_or_404(
            Student.objects.select_related("user").prefetch_related(
                "enrollments__course",
                "enrollments__academic_year",
                "unit_enrollments__offering__course_unit",
            ),
            pk=pk,
        )

        return render(
            request,
            "students/student_detail.html",
            {
                "student": student,
                "overall_balance": get_student_balance(student),
            },
        )


@login_required
@require_POST
def reset_student_password(request, pk):
    if not (
        request.user.is_superuser
        or request.user.role == "ADMIN"
    ):
        messages.error(
            request,
            "You do not have permission to reset student passwords.",
        )
        return redirect("dashboards:home")

    student = get_object_or_404(
        Student.objects.select_related("user"),
        pk=pk,
    )

    temp_password = generate_temporary_password(
        first_name=student.user.first_name or student.user.username,
    )
    student.user.set_password(temp_password)
    student.user.must_change_password = True

    student.user.save(
        update_fields=["password", "must_change_password"]
    )

    messages.success(
        request,
        f"Password for {student.admission_number} reset to '{temp_password}'. "
        "The student can change it at any time.",
    )

    return redirect("students:detail", pk=student.pk)


class StudentUnitListView(
    LoginRequiredMixin,
    UserPassesTestMixin,
    View,
):
    def test_func(self):
        return self.request.user.role == "STUDENT"

    def get(self, request):
        student = get_object_or_404(
            Student,
            user=request.user,
        )

        enrollments = UnitEnrollment.objects.filter(
            student=student,
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        ).select_related(
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        ).prefetch_related(
            "offering__teaching_assignments__teacher__user",
        )

        return render(
            request,
            "students/my_units.html",
            {
                "student": student,
                "enrollments": enrollments,
            },
        )


class StudentUnitDetailView(
    LoginRequiredMixin,
    UserPassesTestMixin,
    View,
):
    def test_func(self):
        return self.request.user.role == "STUDENT"

    def get(self, request, pk):
        student = get_object_or_404(
            Student,
            user=request.user,
        )

        enrollment = get_object_or_404(
            UnitEnrollment.objects.select_related(
                "offering__course",
                "offering__course_unit",
                "offering__academic_year",
                "offering__semester",
            ).prefetch_related(
                "offering__teaching_assignments__teacher__user",
            ),
            pk=pk,
            student=student,
            status=UnitEnrollment.Status.ACTIVE,
        )

        attendance_records = (
            AttendanceRecord.objects
            .filter(
                unit_enrollment=enrollment,
                session__status=AttendanceSession.Status.COMPLETED,
            )
            .select_related("session")
            .order_by("-session__session_date", "-session__lesson_number")
        )

        return render(
            request,
            "students/unit_detail.html",
            {
                "student": student,
                "enrollment": enrollment,
                "attendance_records": attendance_records,
                "attendance_summary": get_attendance_summary(enrollment),
            },
        )
