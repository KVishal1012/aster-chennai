"""Check that a missing source identifier cannot pass as a usable record."""
import unittest

from core.contracts import validate_source_scoped_record


class RecordIdentityTests(unittest.TestCase):
    def test_blank_fields_are_rejected_by_name(self):
        record = dict(jurisdiction_id="chennai", source_key="bus",
                      source_record_id="0", record_kind="stop",
                      source_scope="city", original_status="active",
                      geometry_provenance="published")
        validate_source_scoped_record(record)
        for field in record:
            for blank in ("", None, " \t "):
                with self.subTest(field=field, blank=blank):
                    with self.assertRaisesRegex(ValueError, field):
                        validate_source_scoped_record({**record, field: blank})
