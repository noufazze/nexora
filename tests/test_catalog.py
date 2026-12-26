import unittest
from unittest.mock import patch
from app.catalog import java_for, versions, configured_payload
from fastapi import HTTPException
class CatalogTests(unittest.TestCase):
    @patch("app.catalog.profiles", return_value={})
    def test_empty_profiles(self, _):
        self.assertEqual(versions(), [])
    def test_java(self):
        for v,j in [('1.8',8),('1.8.1',8),('1.17',16),('1.18',17),('1.20.5',21),('1.21.3',21),('26.1',25)]:self.assertEqual(java_for(v),j)
    @patch('app.catalog.releases',return_value=['1.8','1.21.3','1.21.4'])
    @patch('app.catalog.profiles',return_value={'Vanilla':{'egg':3,'startup':'java','environment':{},'version_variable':'VERSION','images':{'21':'image'},'versions':['1.21.3']}})
    def test_configured(self,*args):
        self.assertIn('Vanilla 1.21.3',versions());self.assertNotIn('Vanilla 1.8',versions());self.assertNotIn('Vanilla 1.21.4',versions())
        self.assertEqual(configured_payload('Vanilla 1.21.3')['environment']['VERSION'],'1.21.3')
        with self.assertRaises(HTTPException):configured_payload('Vanilla 1.8')
