import unittest
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/qlora_v163_json_v10.yaml"


class QLoRaDatasetRoutingTests(unittest.TestCase):
    def test_config_routes_to_versioned_data(self):
        with CONFIG.open(encoding="utf-8") as stream:
            config = yaml.safe_load(stream)
        self.assertEqual(config["experiment"]["id"], "xiyansql_v163_json_v10")
        self.assertEqual(config["dataset"]["contract_version"], "1.0")
        for split, count in (("train", 100), ("validation", 7)):
            path = (ROOT / config["paths"][split]).resolve()
            self.assertTrue(path.is_relative_to(ROOT / "data" / "processed"))
            self.assertIn("v1.6.3_json_v1.0", str(path))
            with path.open(encoding="utf-8") as stream:
                rows = [line for line in stream if line.strip()]
            self.assertEqual(len(rows), count)


if __name__ == "__main__":
    unittest.main()
