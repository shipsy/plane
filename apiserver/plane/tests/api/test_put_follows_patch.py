# Python imports
from unittest import mock

# Django imports
from django.test import SimpleTestCase

# Third party imports
from rest_framework.viewsets import ModelViewSet

# Module imports
from plane.app.views.base import BaseViewSet


class GuardedViewSet(BaseViewSet):
    """A viewset that, like the real ones, puts its check on partial_update"""

    def partial_update(self, request, *args, **kwargs):
        return ("partial_update", args, kwargs)


class PutFollowsPatchTest(SimpleTestCase):
    def test_put_is_routed_to_the_viewsets_partial_update(self):
        result = GuardedViewSet().update("request", slug="acme", pk="1")
        self.assertEqual(
            result, ("partial_update", (), {"slug": "acme", "pk": "1"})
        )

    def test_inherited_patch_still_reaches_the_framework_update(self):
        with mock.patch.object(
            ModelViewSet, "update", return_value="framework"
        ) as framework_update:
            result = BaseViewSet().partial_update("request", pk="1")
        self.assertEqual(result, "framework")
        framework_update.assert_called_once_with(
            "request", partial=True, pk="1"
        )

    def test_put_on_a_plain_viewset_is_a_partial_update(self):
        with mock.patch.object(
            ModelViewSet, "update", return_value="framework"
        ) as framework_update:
            result = BaseViewSet().update("request", pk="1")
        self.assertEqual(result, "framework")
        framework_update.assert_called_once_with(
            "request", partial=True, pk="1"
        )
