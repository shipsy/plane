# Django imports
from django.test import SimpleTestCase

# Third party imports
from rest_framework.exceptions import ParseError

# Module imports
from plane.utils.issue_list_params import (
    DEFAULT_ISSUE_ORDER_BY,
    ISSUE_GROUP_BY_FIELDS,
    clean_issue_order_by,
    clean_plain_order_by,
    clean_order_by_in,
    INBOX_ISSUE_ORDER_BY_FIELDS,
    validate_issue_group_by,
)


class IssueGroupByValidationTest(SimpleTestCase):
    def test_known_names_pass(self):
        for name in ISSUE_GROUP_BY_FIELDS:
            self.assertEqual(validate_issue_group_by(name), name)

    def test_unset_passes(self):
        self.assertIsNone(validate_issue_group_by(None))
        self.assertFalse(validate_issue_group_by(False))
        self.assertEqual(validate_issue_group_by(""), "")

    def test_relation_paths_are_rejected(self):
        for value in (
            "created_by__password",
            "workspace__api_tokens__token",
            "created_by__email",
            "state__name",
        ):
            with self.assertRaises(ParseError):
                validate_issue_group_by(value)

    def test_json_key_names_are_rejected(self):
        for value in (
            'description__a" FROM x --',
            "description__key",
            'priority"',
            ["priority"],
        ):
            with self.assertRaises(ParseError):
                validate_issue_group_by(value, "sub_group_by")


class IssueOrderByCleaningTest(SimpleTestCase):
    def test_front_end_orderings_pass(self):
        for value in (
            "-created_at",
            "created_at",
            "-updated_at",
            "priority",
            "-priority",
            "sort_order",
            "state__name",
            "-state__group",
            "assignees__first_name",
            "-labels__name",
            "issue_module__module__name",
            "-issue_cycle__cycle__name",
            "target_date",
            "-estimate_point",
            "link_count",
            "-attachment_count",
            "sub_issues_count",
            "-trip_reference_number",
            "hub_code",
        ):
            self.assertEqual(clean_issue_order_by(value), value)

    def test_other_relation_paths_fall_back(self):
        for value in (
            "created_by__password",
            "-created_by__email",
            "workspace__api_tokens__token",
            "description__key",
        ):
            self.assertEqual(
                clean_issue_order_by(value), DEFAULT_ISSUE_ORDER_BY
            )

    def test_unknown_and_bare_relation_names_fall_back(self):
        for value in ("foo", "labels", "assignees", "workspace", "-created_by"):
            self.assertEqual(
                clean_issue_order_by(value), DEFAULT_ISSUE_ORDER_BY
            )

    def test_caller_default_is_used(self):
        self.assertEqual(
            clean_issue_order_by("created_by__password", "created_at"),
            "created_at",
        )
        self.assertEqual(clean_issue_order_by("state_id", "created_at"), "state_id")

    def test_plain_ordering_for_other_lists(self):
        self.assertEqual(clean_plain_order_by("-created_at", "created_at"), "-created_at")
        self.assertEqual(
            clean_plain_order_by("actor__password", "created_at"), "created_at"
        )
        self.assertEqual(clean_plain_order_by(None, "created_at"), "created_at")

    def test_annotations_can_be_excluded(self):
        self.assertEqual(clean_issue_order_by("link_count"), "link_count")
        self.assertEqual(
            clean_issue_order_by("link_count", "created_at", annotations=()),
            "created_at",
        )

    def test_inbox_orderings(self):
        default = "-issue__created_at"
        for value in ("issue__updated_at", "-issue__sequence_id"):
            self.assertEqual(
                clean_order_by_in(value, INBOX_ISSUE_ORDER_BY_FIELDS, default),
                value,
            )
        self.assertEqual(
            clean_order_by_in(
                "issue__created_by__password",
                INBOX_ISSUE_ORDER_BY_FIELDS,
                default,
            ),
            default,
        )

    def test_malformed_values_fall_back(self):
        for value in ("", None, "--created_at", "?", 'name"', "name desc", 5):
            self.assertEqual(
                clean_issue_order_by(value), DEFAULT_ISSUE_ORDER_BY
            )
