from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from attendance.models import AttendanceSession
from school.models import CourseUnitOffering
from students.models import UnitEnrollment
from students.services import (
    eligible_students_for_offering,
    enroll_students_in_offering,
)

from .forms import (
    TeacherProfileForm,
    TeacherRegistrationForm,
    TeachingAssignmentForm,
)
from .models import TeacherProfile, TeachingAssignment
from .services import register_teacher


class TeacherAdminRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return (
            self.request.user.is_superuser
            or self.request.user.role == "ADMIN"
        )


class TeacherListView(TeacherAdminRequiredMixin, View):
    def get(self, request):
        teachers = TeacherProfile.objects.select_related("user")

        search = request.GET.get("q", "").strip()

        if search:
            teachers = (
                teachers.filter(employee_number__icontains=search)
                | teachers.filter(user__first_name__icontains=search)
                | teachers.filter(user__last_name__icontains=search)
                | teachers.filter(user__username__icontains=search)
            )

        return render(request, "teachers/teacher_list.html", {
            "teachers": teachers.distinct(),
            "search": search,
        })


class TeacherCreateView(TeacherAdminRequiredMixin, View):
    template_name = "teachers/teacher_form.html"

    def get(self, request):
        form = TeacherRegistrationForm()

        return render(request, self.template_name, {
            "form": form,
            "page_title": "Register Teacher",
        })

    def post(self, request):
        form = TeacherRegistrationForm(request.POST)

        if form.is_valid():
            try:
                teacher, temporary_password = register_teacher(
                    form.cleaned_data
                )

                request.session["teacher_registration_result"] = {
                    "teacher_id": teacher.pk,
                    "employee_number": teacher.employee_number,
                    "username": teacher.user.username,
                    "temporary_password": temporary_password,
                }

                messages.success(
                    request,
                    "Teacher registered successfully.",
                )

                return redirect("teachers:registration_success")

            except ValidationError as error:
                form.add_error(None, error)

        return render(request, self.template_name, {
            "form": form,
            "page_title": "Register Teacher",
        })


class TeacherRegistrationSuccessView(TeacherAdminRequiredMixin, View):
    def get(self, request):
        result = request.session.pop(
            "teacher_registration_result",
            None,
        )

        if not result:
            messages.info(
                request,
                "There is no recent teacher registration confirmation.",
            )
            return redirect("teachers:list")

        teacher = get_object_or_404(
            TeacherProfile.objects.select_related("user"),
            pk=result["teacher_id"],
        )

        return render(request, "teachers/registration_success.html", {
            "teacher": teacher,
            "employee_number": result["employee_number"],
            "username": result["username"],
            "temporary_password": result["temporary_password"],
        })


class TeacherDetailView(TeacherAdminRequiredMixin, View):
    def get(self, request, pk):
        teacher = get_object_or_404(
            TeacherProfile.objects.select_related("user").prefetch_related(
                "teaching_assignments__offering__course",
                "teaching_assignments__offering__course_unit",
                "teaching_assignments__offering__academic_year",
                "teaching_assignments__offering__semester",
            ),
            pk=pk,
        )

        return render(request, "teachers/teacher_detail.html", {
            "teacher": teacher,
        })


class TeacherUpdateView(TeacherAdminRequiredMixin, View):
    def get(self, request, pk):
        teacher = get_object_or_404(
            TeacherProfile.objects.select_related("user"),
            pk=pk,
        )

        form = TeacherProfileForm(instance=teacher)

        return render(request, "teachers/teacher_form.html", {
            "form": form,
            "teacher": teacher,
            "page_title": "Edit Teacher",
        })

    def post(self, request, pk):
        teacher = get_object_or_404(TeacherProfile, pk=pk)
        form = TeacherProfileForm(request.POST, instance=teacher)

        if form.is_valid():
            form.save()
            messages.success(
                request,
                "Teacher details updated successfully.",
            )
            return redirect("teachers:detail", pk=teacher.pk)

        return render(request, "teachers/teacher_form.html", {
            "form": form,
            "teacher": teacher,
            "page_title": "Edit Teacher",
        })


class TeachingAssignmentListView(TeacherAdminRequiredMixin, View):
    def get(self, request):
        assignments = TeachingAssignment.objects.select_related(
            "teacher__user",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        )

        search = request.GET.get("q", "").strip()

        if search:
            assignments = (
                assignments.filter(
                    teacher__employee_number__icontains=search
                )
                | assignments.filter(
                    teacher__user__first_name__icontains=search
                )
                | assignments.filter(
                    teacher__user__last_name__icontains=search
                )
                | assignments.filter(
                    offering__course_unit__name__icontains=search
                )
                | assignments.filter(
                    offering__course__name__icontains=search
                )
            )

        return render(request, "teachers/assignment_list.html", {
            "assignments": assignments.distinct(),
            "search": search,
        })


class TeachingAssignmentCreateView(TeacherAdminRequiredMixin, View):
    def get(self, request):
        form = TeachingAssignmentForm()

        return render(request, "teachers/assignment_form.html", {
            "form": form,
        })

    def post(self, request):
        form = TeachingAssignmentForm(request.POST)

        if form.is_valid():
            form.save()
            messages.success(
                request,
                "Teaching assignment created successfully.",
            )
            return redirect("teachers:assignments")

        return render(request, "teachers/assignment_form.html", {
            "form": form,
        })


class TeachingUnitListView(LoginRequiredMixin, View):
    template_name = "teachers/unit_list.html"

    def get(self, request):
        user = request.user
        is_admin = user.is_superuser or user.role == "ADMIN"

        if is_admin:
            assignments = TeachingAssignment.objects.filter(
                offering__is_active=True,
            )
        elif user.role == "TEACHER":
            teacher = TeacherProfile.objects.filter(
                user=user,
                is_active=True,
            ).first()

            if not teacher:
                raise PermissionDenied(
                    "Your teacher profile is not active."
                )

            assignments = TeachingAssignment.objects.filter(
                teacher=teacher,
                offering__is_active=True,
            )
        else:
            raise PermissionDenied(
                "You do not have permission to access teaching units."
            )

        assignments = assignments.select_related(
            "teacher__user",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        ).annotate(
            enrolled_count=Count(
                "offering__student_enrollments",
                filter=Q(
                    offering__student_enrollments__status=(
                        UnitEnrollment.Status.ACTIVE
                    )
                ),
                distinct=True,
            )
        ).order_by(
            "offering__course__name",
            "offering__course_unit__name",
        )

        return render(request, self.template_name, {
            "assignments": assignments,
            "is_admin": is_admin,
        })


class TeachingUnitDetailView(LoginRequiredMixin, View):
    template_name = "teachers/unit_detail.html"

    def get_offering(self, request, pk):
        offering = get_object_or_404(
            CourseUnitOffering.objects.select_related(
                "course",
                "course_unit",
                "academic_year",
                "semester",
            ),
            pk=pk,
        )

        user = request.user

        if user.is_superuser or user.role == "ADMIN":
            return offering

        if user.role != "TEACHER":
            raise PermissionDenied(
                "You cannot access this teaching unit."
            )

        assigned = TeachingAssignment.objects.filter(
            teacher__user=user,
            teacher__is_active=True,
            offering=offering,
        ).exists()

        if not assigned:
            raise PermissionDenied(
                "You are not assigned to teach this course unit."
            )

        return offering

    def get(self, request, pk):
        offering = self.get_offering(request, pk)

        eligible_students = eligible_students_for_offering(
            offering
        )

        enrolled_students = UnitEnrollment.objects.filter(
            offering=offering,
            status=UnitEnrollment.Status.ACTIVE,
        ).select_related(
            "student__user",
            "enrolled_by",
        )

        search = request.GET.get("q", "").strip()

        if search:
            eligible_students = eligible_students.filter(
                Q(admission_number__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
            )

            enrolled_students = enrolled_students.filter(
                Q(student__admission_number__icontains=search)
                | Q(student__user__first_name__icontains=search)
                | Q(student__user__last_name__icontains=search)
            )

        attendance_sessions = (
            offering.attendance_sessions
            .select_related("teacher", "teacher__user")
            .annotate(record_count=Count("attendance_records"))
            .order_by("-session_date", "-lesson_number")
        )

        return render(request, self.template_name, {
            "offering": offering,
            "eligible_students": eligible_students,
            "enrolled_students": enrolled_students,
            "eligible_count": eligible_students.count(),
            "enrolled_count": UnitEnrollment.objects.filter(
                offering=offering,
                status=UnitEnrollment.Status.ACTIVE,
            ).count(),
            "attendance_sessions": attendance_sessions,
            "attendance_session_count": attendance_sessions.count(),
            "completed_session_count": attendance_sessions.filter(
                status=AttendanceSession.Status.COMPLETED
            ).count(),
            "is_admin": (
                request.user.is_superuser or request.user.role == "ADMIN"
            ),
            "search": search,
        })

    def post(self, request, pk):
        offering = self.get_offering(request, pk)

        if not offering.is_active:
            messages.error(
                request,
                "This course unit offering is inactive.",
            )
            return redirect(f"{reverse('teachers:unit_detail', kwargs={'pk': offering.pk})}?tab=students")

        if request.POST.get("action") == "enroll_all":
            student_ids = list(
                eligible_students_for_offering(
                    offering
                ).values_list("pk", flat=True)
            )
        else:
            student_ids = request.POST.getlist("student_ids")

        try:
            result = enroll_students_in_offering(
                offering=offering,
                student_ids=student_ids,
                enrolled_by=request.user,
            )

            messages.success(
                request,
                (
                    f"{result['enrolled']} student(s) enrolled. "
                    f"{result['reactivated']} withdrawn enrollment(s) "
                    "reactivated."
                ),
            )

        except ValidationError as error:
            messages.error(request, " ".join(error.messages))

        return redirect(f"{reverse('teachers:unit_detail', kwargs={'pk': offering.pk})}?tab=students")
