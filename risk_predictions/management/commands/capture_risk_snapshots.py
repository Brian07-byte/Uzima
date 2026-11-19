
from django.core.management.base import BaseCommand

from students.models import UnitEnrollment
from risk_predictions.services.snapshot_capture import (
    capture_unit_feature_snapshot,
)


class Command(BaseCommand):
    help = "Capture feature snapshots for active student-unit enrollments."

    def add_arguments(self, parser):
        parser.add_argument(
            "--enrollment-id",
            type=int,
            help="Capture a snapshot for one specific unit enrollment.",
        )

    def handle(self, *args, **options):
        enrollment_id = options.get("enrollment_id")

        enrollments = UnitEnrollment.objects.filter(
            status=UnitEnrollment.Status.ACTIVE
        ).select_related(
            "student",
            "offering",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        )

        if enrollment_id:
            enrollments = enrollments.filter(id=enrollment_id)

        total = enrollments.count()

        if total == 0:
            self.stdout.write(
                self.style.WARNING("No active unit enrollments found.")
            )
            return

        created_count = 0
        existing_count = 0
        failed_count = 0

        self.stdout.write(
            f"Processing {total} active unit enrollment(s)..."
        )

        for enrollment in enrollments:
            try:
                snapshot, created = capture_unit_feature_snapshot(
                    unit_enrollment=enrollment
                )

                if created:
                    created_count += 1
                else:
                    existing_count += 1

            except Exception as error:
                failed_count += 1
                self.stderr.write(
                    self.style.ERROR(
                        f"Enrollment {enrollment.id} failed: {error}"
                    )
                )

        self.stdout.write("")
        self.stdout.write("========== SNAPSHOT CAPTURE SUMMARY ==========")
        self.stdout.write(f"Total enrollments: {total}")
        self.stdout.write(
            self.style.SUCCESS(f"Created: {created_count}")
        )
        self.stdout.write(f"Already existed: {existing_count}")
        self.stdout.write(f"Failed: {failed_count}")
