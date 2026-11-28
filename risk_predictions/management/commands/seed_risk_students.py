from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from attendance.models import AttendanceRecord, AttendanceSession
from finance.models import FeeInvoice, FeeStructure
from school.models import AcademicYear, CourseUnitOffering, Semester
from students.models import Student, StudentEnrollment, UnitEnrollment
from students.services import generate_temporary_password
from teachers.models import TeacherProfile, TeachingAssignment

try:
    from academics.models import Assessment, AssessmentSubmission
except ImportError:
    from academics.models import Assessment, AssessmentSubmission

User = get_user_model()


SEED_PROFILES = [
    # 1-3: Original anchor students (UZ/05/2026 .. UZ/07/2026)
    ("UZ/05/2026", "Kevin", "Mwangi", "kevin.mwangi@uzima.ac.ke", Student.Gender.MALE, 14, 1, 1, 4.5, 4.5, 9.0, 8.5, "LOW"),
    ("UZ/06/2026", "Mercy", "Njeri", "mercy.njeri@uzima.ac.ke", Student.Gender.FEMALE, 11, 1, 4, 3.0, 3.0, 6.0, 6.0, "MEDIUM"),
    ("UZ/07/2026", "Faith", "Otieno", "faith.otieno@uzima.ac.ke", Student.Gender.FEMALE, 7, 1, 8, 2.0, 1.5, 3.5, 3.5, "HIGH"),
    # 4-20: Additional 17 students (UZ/08/2026 .. UZ/24/2026) -> 20 total
    ("UZ/08/2026", "Brian", "Kamau", "brian.kamau@uzima.ac.ke", Student.Gender.MALE, 15, 1, 0, 5.0, 4.5, 9.5, 9.0, "LOW"),
    ("UZ/09/2026", "Amina", "Hassan", "amina.hassan@uzima.ac.ke", Student.Gender.FEMALE, 14, 0, 2, 4.5, 4.0, 8.5, 8.0, "LOW"),
    ("UZ/10/2026", "David", "Ochieng", "david.ochieng@uzima.ac.ke", Student.Gender.MALE, 13, 2, 1, 4.0, 4.5, 8.0, 7.5, "LOW"),
    ("UZ/11/2026", "Grace", "Wanjiku", "grace.wanjiku@uzima.ac.ke", Student.Gender.FEMALE, 15, 0, 1, 4.5, 5.0, 9.0, 8.5, "LOW"),
    ("UZ/12/2026", "Samuel", "Mutua", "samuel.mutua@uzima.ac.ke", Student.Gender.MALE, 13, 1, 2, 4.0, 4.0, 7.5, 8.0, "LOW"),
    ("UZ/13/2026", "Esther", "Chebet", "esther.chebet@uzima.ac.ke", Student.Gender.FEMALE, 14, 1, 1, 4.5, 4.0, 8.0, 8.5, "LOW"),
    ("UZ/14/2026", "Dennis", "Kiptoo", "dennis.kiptoo@uzima.ac.ke", Student.Gender.MALE, 11, 2, 3, 3.5, 3.0, 6.5, 6.0, "MEDIUM"),
    ("UZ/15/2026", "Joyce", "Nyambura", "joyce.nyambura@uzima.ac.ke", Student.Gender.FEMALE, 12, 0, 4, 3.0, 3.5, 5.5, 6.0, "MEDIUM"),
    ("UZ/16/2026", "Peter", "Kariuki", "peter.kariuki@uzima.ac.ke", Student.Gender.MALE, 10, 2, 4, 3.0, 2.5, 6.0, 5.5, "MEDIUM"),
    ("UZ/17/2026", "Sharon", "Achieng", "sharon.achieng@uzima.ac.ke", Student.Gender.FEMALE, 11, 1, 4, 2.5, 3.0, 6.0, 5.5, "MEDIUM"),
    ("UZ/18/2026", "Victor", "Njoroge", "victor.njoroge@uzima.ac.ke", Student.Gender.MALE, 12, 1, 3, 3.5, 3.0, 5.0, 5.5, "MEDIUM"),
    ("UZ/19/2026", "Naomi", "Wambui", "naomi.wambui@uzima.ac.ke", Student.Gender.FEMALE, 10, 1, 5, 2.5, 3.0, 5.5, 5.0, "MEDIUM"),
    ("UZ/20/2026", "Collins", "Odhiambo", "collins.odhiambo@uzima.ac.ke", Student.Gender.MALE, 6, 1, 9, 1.5, 2.0, 3.0, 3.0, "HIGH"),
    ("UZ/21/2026", "Beatrice", "Muthoni", "beatrice.muthoni@uzima.ac.ke", Student.Gender.FEMALE, 8, 0, 8, 2.0, 1.5, 4.0, 3.0, "HIGH"),
    ("UZ/22/2026", "Kelvin", "Korir", "kelvin.korir@uzima.ac.ke", Student.Gender.MALE, 5, 2, 9, 1.5, 1.0, 2.5, 3.0, "HIGH"),
    ("UZ/23/2026", "Lydia", "Akinyi", "lydia.akinyi@uzima.ac.ke", Student.Gender.FEMALE, 7, 1, 8, 2.0, 2.0, 3.0, 2.5, "HIGH"),
    ("UZ/24/2026", "Martin", "Maina", "martin.maina@uzima.ac.ke", Student.Gender.MALE, 6, 0, 10, 1.0, 1.5, 2.5, 2.0, "HIGH"),
]


class Command(BaseCommand):
    help = "Seed 20 Low, Medium, and High pre-exam risk students starting at UZ/05/2026."

    def ensure_invoice(self, student, course, academic_year, semester, study_year, issued_by, today):
        fee_structure = FeeStructure.objects.filter(
            course=course,
            academic_year=academic_year,
            semester=semester,
            study_year=study_year,
            is_active=True,
        ).first()

        if not fee_structure:
            fee_structure = FeeStructure.objects.create(
                course=course,
                academic_year=academic_year,
                semester=semester,
                study_year=study_year,
                amount=Decimal("25000.00"),
                description="Auto-created for sample risk seeding",
                is_active=True,
            )

        invoice = FeeInvoice.objects.filter(
            student=student,
            fee_structure=fee_structure,
        ).first()

        if not invoice:
            invoice_num = (
                f"INV-{student.admission_number.replace('/', '-')}"
                f"-{semester.semester_number}"
            )
            invoice = FeeInvoice.objects.create(
                student=student,
                fee_structure=fee_structure,
                invoice_number=invoice_num,
                amount=fee_structure.amount,
                due_date=today + timedelta(days=30),
                issued_by=issued_by,
            )
        return invoice

    def upsert_student(
        self,
        *,
        admission_number,
        first_name,
        last_name,
        email,
        gender,
        course,
        academic_year,
        semester,
        study_year,
        admin_user,
        today,
    ):
        temp_password = generate_temporary_password(first_name=first_name, year=2026)

        user, created = User.objects.get_or_create(
            username=admission_number,
            defaults={
                "email": email,
                "first_name": first_name,
                "last_name": last_name,
                "role": User.Role.STUDENT,
                "must_change_password": True,
                "is_active": True,
            },
        )
        if created:
            user.set_password(temp_password)
            user.save()

        student, _ = Student.objects.get_or_create(
            admission_number=admission_number,
            defaults={
                "user": user,
                "admission_date": today.replace(year=2026),
                "gender": gender,
                "address": "Nairobi, Kenya",
                "guardian_name": f"Guardian of {first_name}",
                "guardian_phone": "0700000000",
            },
        )

        enrollment, _ = StudentEnrollment.objects.get_or_create(
            student=student,
            academic_year=academic_year,
            defaults={
                "course": course,
                "study_year": study_year,
                "status": StudentEnrollment.Status.ACTIVE,
            },
        )

        self.ensure_invoice(
            student=student,
            course=course,
            academic_year=academic_year,
            semester=semester,
            study_year=study_year,
            issued_by=admin_user,
            today=today,
        )
        return student, enrollment, temp_password

    def apply_attendance_profile(
        self,
        *,
        enrollment,
        offering,
        teacher,
        present_count,
        late_count,
        absent_count,
        excused_count=0,
        today,
    ):
        unit_enrollment, _ = UnitEnrollment.objects.get_or_create(
            student=enrollment.student,
            offering=offering,
            defaults={
                "status": UnitEnrollment.Status.ACTIVE,
                "enrolled_by": teacher.user,
            },
        )

        statuses = (
            [AttendanceRecord.Status.PRESENT] * present_count
            + [AttendanceRecord.Status.LATE] * late_count
            + [AttendanceRecord.Status.ABSENT] * absent_count
            + [AttendanceRecord.Status.EXCUSED] * excused_count
        )

        total_lessons = len(statuses)
        if offering.planned_lessons < total_lessons:
            offering.planned_lessons = total_lessons
            offering.save(update_fields=["planned_lessons"])

        for idx, status_val in enumerate(statuses, start=1):
            session_date = today - timedelta(days=(total_lessons - idx + 1) * 2)
            session, _ = AttendanceSession.objects.get_or_create(
                offering=offering,
                lesson_number=idx,
                defaults={
                    "teacher": teacher,
                    "session_date": session_date,
                    "topic": f"Topic {idx}",
                    "status": AttendanceSession.Status.COMPLETED,
                },
            )
            if session.status != AttendanceSession.Status.COMPLETED:
                session.status = AttendanceSession.Status.COMPLETED
                session.save(update_fields=["status"])

            AttendanceRecord.objects.update_or_create(
                session=session,
                unit_enrollment=unit_enrollment,
                defaults={
                    "status": status_val,
                    "remarks": f"Seeded {status_val.lower()}",
                },
            )

        return unit_enrollment

    def apply_coursework_marks(
        self,
        *,
        unit_enrollment,
        created_by,
        marked_by,
        now,
        cat1,
        cat2,
        assign1,
        assign2,
    ):
        offering = unit_enrollment.offering
        score_map = {
            Assessment.Type.CAT_1: Decimal(str(cat1)),
            Assessment.Type.CAT_2: Decimal(str(cat2)),
            Assessment.Type.ASSIGNMENT_1: Decimal(str(assign1)),
            Assessment.Type.ASSIGNMENT_2: Decimal(str(assign2)),
        }

        for assessment_type, marks_val in score_map.items():
            max_allowed = Decimal(str(Assessment.MAX_MARKS[assessment_type]))
            if marks_val > max_allowed:
                raise CommandError(
                    f"{assessment_type} marks ({marks_val}) exceed max ({max_allowed})."
                )

            assessment, _ = Assessment.objects.get_or_create(
                offering=offering,
                assessment_type=assessment_type,
                defaults={
                    "instructions": f"Seeded {assessment_type} assessment.",
                    "due_date": now + timedelta(days=7),
                    "is_published": True,
                    "published_at": now,
                    "created_by": created_by,
                },
            )
            if not assessment.is_published:
                assessment.is_published = True
                if not assessment.published_at:
                    assessment.published_at = now
                assessment.save(update_fields=["is_published", "published_at"])

            submission, sub_created = AssessmentSubmission.objects.get_or_create(
                assessment=assessment,
                unit_enrollment=unit_enrollment,
                defaults={
                    "answer_text": "Seeded coursework submission.",
                    "submitted_at": now - timedelta(days=1),
                    "marks": marks_val,
                    "feedback": "Seeded score",
                    "marked_by": marked_by,
                    "marked_at": now,
                },
            )
            if not sub_created:
                submission.answer_text = submission.answer_text or "Seeded coursework submission."
                submission.submitted_at = submission.submitted_at or (now - timedelta(days=1))
                submission.marks = marks_val
                submission.feedback = "Seeded score"
                submission.marked_by = marked_by
                submission.marked_at = now
                submission.save()

    @transaction.atomic
    def handle(self, *args, **options):
        now = timezone.now()
        today = timezone.localdate()
        admin_user = User.objects.filter(is_superuser=True).first() or User.objects.first()
        if not admin_user:
            raise CommandError("No user found in database to set as created_by/issued_by.")

        academic_year = (
            AcademicYear.objects.filter(is_active=True).order_by("-start_date").first()
            or AcademicYear.objects.order_by("-start_date").first()
        )
        if not academic_year:
            raise CommandError("No AcademicYear found in the database.")

        semester = (
            Semester.objects.filter(academic_year=academic_year, is_active=True)
            .order_by("semester_number")
            .first()
            or Semester.objects.filter(academic_year=academic_year)
            .order_by("semester_number")
            .first()
        )
        if not semester:
            raise CommandError("No Semester found for the active academic year.")

        offering = (
            CourseUnitOffering.objects.filter(
                academic_year=academic_year,
                semester=semester,
                is_active=True,
            )
            .select_related("course", "course_unit")
            .first()
        )
        if not offering:
            raise CommandError(
                "No active CourseUnitOffering found. Create a course, unit offering, and teacher assignment first."
            )

        assignment = (
            TeachingAssignment.objects.filter(offering=offering)
            .select_related("teacher__user")
            .first()
        )
        if assignment:
            teacher = assignment.teacher
        else:
            teacher = TeacherProfile.objects.filter(is_active=True).select_related("user").first()
            if not teacher:
                raise CommandError("No active TeacherProfile found.")
            TeachingAssignment.objects.get_or_create(teacher=teacher, offering=offering)

        self.stdout.write(self.style.SUCCESS(f"\nSeeding {len(SEED_PROFILES)} Risk Profiles:"))

        for (
            adm_no,
            first_name,
            last_name,
            email,
            gender,
            present_cnt,
            late_cnt,
            absent_cnt,
            cat1,
            cat2,
            assign1,
            assign2,
            tier,
        ) in SEED_PROFILES:
            student, enrollment, pw = self.upsert_student(
                admission_number=adm_no,
                first_name=first_name,
                last_name=last_name,
                email=email,
                gender=gender,
                course=offering.course,
                academic_year=academic_year,
                semester=semester,
                study_year=offering.study_year,
                admin_user=admin_user,
                today=today,
            )
            ue = self.apply_attendance_profile(
                enrollment=enrollment,
                offering=offering,
                teacher=teacher,
                present_count=present_cnt,
                late_count=late_cnt,
                absent_count=absent_cnt,
                today=today,
            )
            self.apply_coursework_marks(
                unit_enrollment=ue,
                created_by=teacher.user,
                marked_by=teacher.user,
                now=now,
                cat1=cat1,
                cat2=cat2,
                assign1=assign1,
                assign2=assign2,
            )

            total_lessons = present_cnt + late_cnt + absent_cnt
            att_pct = ((present_cnt + 0.5 * late_cnt) / total_lessons) * 100.0
            cw_total = cat1 + cat2 + assign1 + assign2
            self.stdout.write(
                f"  [{tier:6}] {student.admission_number} - {student.user.get_full_name():16} "
                f"| Pass: {pw:14} | Att: {att_pct:5.2f}% ({present_cnt + late_cnt}/{total_lessons}) "
                f"| CW: {cw_total:4.1f}/30"
            )
