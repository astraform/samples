"""Validate the reviewed release selectors without invoking Docker."""
import unittest

from scripts import release


class RetailReleaseTest(unittest.TestCase):
    def setUp(self):
        self.images = {"tools": "ghcr.io/astraform/samples-retail-returns-tools@sha256:" + "b" * 64}
        self.selection = {
            "name": "retail-returns", "packager": release.RETAIL_PACKAGER,
            "packagingRevision": "c" * 40, "sourceRevision": "a" * 40,
            "scenario": "returns", "images": self.images, "archiveSha256": "d" * 64,
        }
        self.configuration = {"version": "v0.2.5", "platformRelease": "v0.5.2", "starters": [self.selection]}

    def test_release_rejects_other_scenarios_images_and_conflicting_selectors(self):
        self.assertEqual(release.reviewed_starters(self.configuration)[0][2],
                         "astraform-retail-returns-starter-v0.2.5.tar.gz")
        for changes in ({"images": {"tools": "ghcr.io/astraform/samples-banking-starter-advice@sha256:" + "c" * 64}},
                        {"name": "different-shop"}, {"scenario": "scheduled"}, {"bank": "python"}, {"images": {}},
                        {"images": {**self.images, "domain": self.images["tools"]}},
                        {"images": {"tools": "registry.example/tools@sha256:" + "b" * 64}},
                        {"images": {"tools": "registry.example/tools:latest"}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                release.reviewed_starters({**self.configuration, "starters": [{**self.selection, **changes}]})
