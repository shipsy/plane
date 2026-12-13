# Python imports
import re

# Third party imports
from rest_framework.exceptions import ParseError

# The names issue lists may group by. These are the names
# plane.utils.grouper.issue_group_values knows how to build groups for;
# anything else is a model field path chosen by the caller.
ISSUE_GROUP_BY_FIELDS = frozenset(
    {
        "state_id",
        "labels__id",
        "assignees__id",
        "issue_module__module_id",
        "cycle_id",
        "project_id",
        "priority",
        "state__group",
        "target_date",
        "start_date",
        "target_date_time",
        "start_date_time",
        "created_by",
    }
)

# Orderings that follow a relation. Every other ordering must be a plain
# column or annotation name of the issue list itself (no "__" path).
ISSUE_ORDER_BY_RELATION_FIELDS = frozenset(
    {
        "state__name",
        "state__group",
        "assignees__first_name",
        "labels__name",
        "issue_module__module__name",
        "issue_cycle__cycle__name",
    }
)

DEFAULT_ISSUE_ORDER_BY = "-created_at"

_PLAIN_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def validate_issue_group_by(value, param="group_by"):
    """Return value when it is a known grouping name (or unset), else 400"""
    if not value:
        return value
    if not isinstance(value, str) or value not in ISSUE_GROUP_BY_FIELDS:
        raise ParseError(detail=f"Invalid {param} parameter.")
    return value


def clean_issue_order_by(value):
    """Return value when it is an allowed issue ordering, else the default"""
    if not isinstance(value, str) or not value:
        return DEFAULT_ISSUE_ORDER_BY
    name = value[1:] if value.startswith("-") else value
    if name in ISSUE_ORDER_BY_RELATION_FIELDS:
        return value
    if "__" in name or not _PLAIN_NAME.match(name):
        return DEFAULT_ISSUE_ORDER_BY
    return value
