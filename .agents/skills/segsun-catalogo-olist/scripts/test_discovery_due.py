"""Check delayed wakes using fixture timestamps; no ERP or real queue access."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from agent_cli import discovery_due

class DiscoveryDueTests(unittest.TestCase):
    def at(self, day, hour, minute=0):
        return datetime(2026, 11, day, hour, minute, tzinfo=ZoneInfo('America/Sao_Paulo'))
    def test_delayed_heartbeat_requires_scan(self):
        self.assertTrue(discovery_due(self.at(4,16,57), [8,13,17], self.at(3,17,1).timestamp()))
        self.assertFalse(discovery_due(self.at(4,16,57), [8,13,17], self.at(4,13,2).timestamp()))
    def test_overnight_and_missing(self):
        self.assertFalse(discovery_due(self.at(5,7), [8,13,17], self.at(4,17,2).timestamp()))
        self.assertTrue(discovery_due(self.at(4,9), [8,13,17], None))

if __name__ == '__main__':
    unittest.main()
