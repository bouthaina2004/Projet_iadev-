import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src import data_loader as loader


class DatasetTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.cache = root / "cache" / "J2.json"
        self.source = root / "download.json"
        self.enterContext(patch.object(loader, "LOCAL_COPY", self.cache))
        self.download = self.enterContext(patch.object(loader, "hf_hub_download",
                                                       return_value=str(self.source)))
        self.instance = {
            "instance_id": "test", "num_jobs": 1, "num_machines": 1,
            "jobs": [[{"machine": 7, "processing_time": 5, "operation": 1}]],
            "disruptions": [{"type": "machine_breakdown", "machine_id": 7,
                             "start_time": 0, "duration": 1}],
        }
        self.data = {"tier": "J2", "num_instances": 1, "instances": [self.instance]}
        self.source.write_text(json.dumps(self.data), encoding="utf-8")

    def test_download_then_local_cache(self):
        self.assertEqual(loader.load_j2_dataset(), self.data)
        self.assertEqual(loader.load_j2_dataset(), self.data)
        self.download.assert_called_once_with(repo_id="GloriaGeng/REALM-Bench",
                                              filename="JSSP/J2.json", repo_type="dataset")
        loader.load_j2_dataset(force_download=True)
        self.assertEqual(self.download.call_count, 2)

    def test_failed_refresh_keeps_valid_cache(self):
        loader.load_j2_dataset()
        for bad in ("{", "null", "{}", '{"tier":"J2","instances":[]}'):
            self.source.write_text(bad, encoding="utf-8")
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                loader.load_j2_dataset(force_download=True)
            self.assertEqual(loader.load_j2_dataset(), self.data)
        self.download.side_effect = ConnectionError("offline")
        with self.assertRaises(ConnectionError):
            loader.load_j2_dataset(force_download=True)
        self.assertEqual(loader.load_j2_dataset(), self.data)

    def test_corrupt_instance_rejected_before_caching(self):
        for change in ({"instance_id": ""}, {"num_jobs": 3}, {"jobs": [[]]},
                       {"num_machines": 2}, {"disruptions": [1]},
                       {"disruptions": [{"type": "supply_delay", "start_time": 0, "duration": 0}]},
                       {"disruptions": [dict(self.instance["disruptions"][0], machine_id=0)]},
                       {"jobs": [[dict(self.instance["jobs"][0][0], processing_time=-1)]]}):
            data = dict(self.data, instances=[dict(self.instance, **change)])
            self.source.write_text(json.dumps(data), encoding="utf-8")
            with self.subTest(change=change), self.assertRaises(ValueError):
                loader.load_j2_dataset()
            self.assertFalse(self.cache.exists())
