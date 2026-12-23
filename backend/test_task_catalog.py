"""Offline regression: subset labels must match selectable language tasks."""
import os
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP","True")
import unittest
from common import task_subset_catalog,tasks_for


class TaskCatalogTests(unittest.TestCase):
    def test_retail_counts_match_language_population(self):
        for language,full_count in (("zh",50),("en",114)):
            with self.subTest(language=language):
                catalog={row["name"]:row for row in task_subset_catalog(language)}
                for subset,expected in (("retail_114",full_count),("retail_50",50)):
                    row=catalog[subset]
                    self.assertIsNone(row["error"])
                    self.assertEqual(row["count"],expected)
                    self.assertEqual(row["count"],len(tasks_for("retail",language,subset)))
                self.assertEqual(catalog["retail_114"]["original_count"],114)
                self.assertEqual(catalog["retail_114"]["language"],language)

    def test_unadapted_domain_is_unavailable(self):
        catalog={row["name"]:row for row in task_subset_catalog("zh")}
        row=catalog["banking_knowledge_97"]
        self.assertEqual(row["original_count"],97)
        self.assertEqual(row["count"],0)
        self.assertTrue(row["error"])


if __name__=="__main__":
    unittest.main()
