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

# Orderings that follow a relation. Every other ordering must be a column of
# the issue itself or one of the annotations the issue lists add.
ISSUE_ORDER_BY_RELATION_FIELDS = frozenset(
    {
        "state__name",
        "state__group",
        "assignees__first_name",
        "labels__name",
        "issue_module__module__name",
        "issue_cycle__cycle__name",
        # the front end sorts by the estimate relation by its plain name
        "estimate_point",
    }
)

ISSUE_ORDER_BY_ANNOTATIONS = frozenset(
    {
        "cycle_id",
        "link_count",
        "attachment_count",
        "sub_issues_count",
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


def _issue_columns():
    """Names of the issue's own columns; relations only by their _id name"""
    # Imported here: the models import utilities from this package
    from plane.db.models import Issue

    names = set()
    for field in Issue._meta.concrete_fields:
        names.add(field.attname)
        if not field.is_relation:
            names.add(field.name)
    return names


def clean_issue_order_by(
    value, default=DEFAULT_ISSUE_ORDER_BY, annotations=ISSUE_ORDER_BY_ANNOTATIONS
):
    """
    Return value when it is an allowed issue ordering, else the default.
    Pass annotations=() for a list whose queryset does not add them.
    """
    if not isinstance(value, str) or not value:
        return default
    name = value[1:] if value.startswith("-") else value
    if (
        name in ISSUE_ORDER_BY_RELATION_FIELDS
        or name in annotations
        or name in _issue_columns()
    ):
        return value
    return default


# Orderings the intake (inbox) list offers
INBOX_ISSUE_ORDER_BY_FIELDS = frozenset(
    {"issue__created_at", "issue__updated_at", "issue__sequence_id"}
)


def clean_order_by_in(value, allowed, default):
    """Keep an ordering only when its name is in allowed, else the default"""
    if not isinstance(value, str) or not value:
        return default
    name = value[1:] if value.startswith("-") else value
    return value if name in allowed else default


def clean_plain_order_by(value, default):
    """
    For lists of other models: keep an ordering only when it is a plain
    name with no relation path, else the default
    """
    if not isinstance(value, str) or not value:
        return default
    name = value[1:] if value.startswith("-") else value
    if "__" in name or not _PLAIN_NAME.match(name):
        return default
    return value
