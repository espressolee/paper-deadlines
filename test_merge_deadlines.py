import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import merge_deadlines as merger


def zone(tzid, offset="-1200"):
    return (f"BEGIN:VTIMEZONE\nTZID:{tzid}\nBEGIN:STANDARD\n"
            f"DTSTART:19700101T000000\nTZOFFSETFROM:{offset}\nTZOFFSETTO:{offset}\n"
            "END:STANDARD\nEND:VTIMEZONE\n")


def event(uid, start="DTSTART:20270104T235959Z", extra=""):
    return (f"BEGIN:VEVENT\nUID:{uid}\nDTSTAMP:20261225T000000Z\n"
            f"{start}\n{extra}END:VEVENT\n")


class TimezoneTests(unittest.TestCase):
    def merge(self, **feeds):
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "merged.ics"
            with (patch.multiple(merger, SUBFIELDS=list(feeds), OUT=out,
                                 CUTOFF="20261225", MANUAL_EVENTS=[], VENUE_ALLOWLIST=[],
                                 fetch=feeds.__getitem__), contextlib.redirect_stderr(stderr),
                  contextlib.redirect_stdout(io.StringIO())):
                merger.main()
            return out.read_bytes(), stderr.getvalue()

    def test_copies_only_kept_references_before_events(self):
        first = zone("Example:-12") + zone("End") + zone("Except") + zone("Recurrence")
        first += zone("Past") + zone("Fake")
        first += event("past", "DTSTART;TZID=Past:20260104T235959")
        first += event("a", 'DTSTART;X-NOTE=":;TZID=Fake";tZiD="Example:\n\t-12":20270104T235959',
                       "DTEND;TZID=End:20270105T000000\nEXDATE;TZID=Except:20270106T235959\n"
                       "RECURRENCE-ID;TZID=Recurrence:20270104T235959\n")
        second = zone("Example:\n -12") + zone("Duplicate")
        second += event("b", 'DTSTART;TZID="Example:-12":20270104T235959')
        second += event("b", "DTSTART;TZID=Duplicate:20270105T235959")
        merged, warnings = self.merge(A=first.replace("\n", "\r\n"), B=second)
        self.assertEqual(warnings, "")
        self.assertEqual(merged.count(b"BEGIN:VTIMEZONE\r\n"), 4)
        for tzid in (b"Example:-12", b"End", b"Except", b"Recurrence"):
            self.assertEqual(merged.count(b"\r\nTZID:" + tzid + b"\r\n"), 1)
        self.assertLess(merged.rindex(b"END:VTIMEZONE"), merged.index(b"BEGIN:VEVENT"))
        self.assertIn(b'tZiD="Example:\r\n\t-12":20270104T235959\r\n', merged)
        self.assertEqual(merged.count(b"BEGIN:VEVENT\r\n"), 2)

    def test_missing_and_conflicting_definitions_do_not_change_events(self):
        a = zone("Conflict") + zone("OnlyA") + zone("Safe")
        a += event("a", "DTSTART;TZID=Conflict:20270104T235959", "EXDATE;TZID=OnlyA:20270104T235959\n")
        b = zone("Conflict", "-1100") + zone("Safe", "-1100")
        b += event("b", "DTSTART;TZID=Conflict:20270104T235959", "EXDATE;TZID=OnlyA:20270104T235959\n")
        b += event("c", "DTSTART;TZID=Missing:20270104T235959")
        a += event("d", "DTSTART;TZID=Safe:20270104T235959")
        merged, warnings = self.merge(A=a, B=b)
        self.assertEqual(merged.count(b"BEGIN:VTIMEZONE\r\n"), 1)
        self.assertIn(b"\r\nTZID:Safe\r\n", merged)
        self.assertIn("conflicting VTIMEZONE", warnings)
        self.assertIn("'Conflict'", warnings)
        for tzid in ("OnlyA", "Missing"):
            self.assertIn(f"missing VTIMEZONE for '{tzid}' in B", warnings)
        self.assertEqual(merged.count(b"BEGIN:VEVENT\r\n"), 4)
        self.assertIn(b"DTSTART;TZID=Conflict:20270104T235959\r\n", merged)
        self.assertIn(b"EXDATE;TZID=OnlyA:20270104T235959\r\n", merged)

    def test_broken_zone_does_not_copy_nested_event(self):
        start = "DTSTART;TZID=Broken:20270104T235959"
        source = "BEGIN:VTIMEZONE\nTZID:Broken\n" + event("a", start) + "END:VTIMEZONE\n"
        merged, warnings = self.merge(A=source)
        self.assertNotIn(b"BEGIN:VTIMEZONE", merged)
        self.assertIn("missing VTIMEZONE for 'Broken' in A", warnings)
        self.assertEqual(merged.count(b"BEGIN:VEVENT\r\n"), 1)
        self.assertIn(start.encode(), merged)


if __name__ == "__main__":
    unittest.main()
