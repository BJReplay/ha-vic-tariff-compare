"""Catch an invalid or placeholder boundary source before deployment."""
from pathlib import Path
import unittest
from urllib.parse import urlsplit
from runpy import run_path


class DistributorSourceTests(unittest.TestCase):
    def test_source_is_the_public_victorian_distributor_query(self):
        module = Path(__file__).resolve().parents[1] / 'custom_components/vic_tariff_compare/distributor_data.py'
        source = urlsplit(run_path(str(module))['SOURCE'])
        self.assertEqual(source.scheme, 'https')
        self.assertEqual(source.netloc, 'spatial.planning.vic.gov.au')
        self.assertEqual(source.path, '/gis/rest/services/electricity_infrastructure/MapServer/9/query')
        self.assertFalse(source.query or source.fragment)
