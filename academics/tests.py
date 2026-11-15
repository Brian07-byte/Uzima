from django.test import SimpleTestCase

from .models import Assessment


class AssessmentRulesTests(SimpleTestCase):

    def test_fixed_assessment_maximums(self):
        expected_marks = {
            Assessment.Type.CAT_1: 5,
            Assessment.Type.CAT_2: 5,
            Assessment.Type.ASSIGNMENT_1: 10,
            Assessment.Type.ASSIGNMENT_2: 10,
            Assessment.Type.EXAM: 70,
        }

        self.assertEqual(
            Assessment.MAX_MARKS,
            expected_marks,
        )

    def test_total_assessment_marks_equal_100(self):
        self.assertEqual(
            sum(Assessment.MAX_MARKS.values()),
            100,
        )

        self.assertEqual(
            Assessment.TOTAL_MAX_MARKS,
            100,
        )