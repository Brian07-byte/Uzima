
from django.core.management.base import BaseCommand, CommandError

from students.models import UnitEnrollment
from risk_predictions.services.snapshot_capture import (
    capture_unit_feature_snapshot,
)


class Command(BaseCommand):
    help = (
        "Capture timestamped attendance and coursework features "
        "for active student unit enrollments."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--enrollment-id",
            type=int,
            help="Capture features for one specific UnitEnrollment ID.",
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
            enrollments = enrollments.filter(pk=enrollment_id)

            if not enrollments.exists():
                raise CommandError(
                    f"Active unit enrollment {enrollment_id} was not found."
                )

        total = enrollments.count()
        created_count = 0
        existing_count = 0
        failed_count = 0

        self.stdout.write(
            self.style.NOTICE(
                f"Capturing feature snapshots for {total} enrollment(s)..."
            )
        )

        for enrollment in enrollments.iterator():
            try:
                snapshot, created = capture_unit_feature_snapshot(
                    enrollment
                )

                if created:
                    created_count += 1
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"Captured snapshot for enrollment "
                            f"{enrollment.pk} (snapshot {snapshot.pk})."
                        )
                    )
                else:
                    existing_count += 1
                    self.stdout.write(
                        f"Snapshot already exists for enrollment "
                        f"{enrollment.pk}."
                    )

            except Exception as exc:
                failed_count += 1
                self.stderr.write(
                    self.style.ERROR(
                        f"Failed enrollment {enrollment.pk}: {exc}"
                    )
                )

        self.stdout.write("")
        self.stdout.write("Snapshot capture summary")
        self.stdout.write(f"Total processed: {total}")
        self.stdout.write(f"Created: {created_count}")
        self.stdout.write(f"Already existed: {existing_count}")
        self.stdout.write(f"Failed: {failed_count}")

        if failed_count:
            self.stdout.write(
                self.style.WARNING(
                    "Some snapshots could not be captured. "
                    "Review the errors above."
                )
            )
