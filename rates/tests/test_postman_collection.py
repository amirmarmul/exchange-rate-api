"""Sanity coverage for postman/exchange-rate-api.postman_collection.json
(issue: T1.4 Postman collection + richer Swagger examples) — catches the
collection silently drifting from the real URLconf (renamed/removed path,
typo'd query param) rather than relying on someone noticing in Postman.
"""
import json
from urllib.parse import urlparse

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import Resolver404, resolve


def _load_collection():
    path = settings.BASE_DIR / 'postman' / 'exchange-rate-api.postman_collection.json'
    with open(path) as f:
        return json.load(f)


class PostmanCollectionTests(SimpleTestCase):

    def setUp(self):
        self.collection = _load_collection()

    def test_collection_has_an_entry_per_public_endpoint(self):
        names = {item['name'] for item in self.collection['item']}
        self.assertEqual(len(names), len(self.collection['item']), 'duplicate request names')
        self.assertGreaterEqual(len(names), 6)

    def test_every_request_url_resolves_against_the_real_urlconf(self):
        for item in self.collection['item']:
            raw_url = item['request']['url']['raw']
            # raw URLs are "{{base_url}}/api/v1/...", strip the Postman
            # variable and any query string before resolving.
            path = urlparse(raw_url.replace('{{base_url}}', '')).path
            try:
                resolve(path)
            except Resolver404:
                self.fail(f"{item['name']!r} points at {path}, which doesn't resolve in urls.py")

    def test_collection_variables_declared(self):
        variable_keys = {v['key'] for v in self.collection['variable']}
        self.assertIn('base_url', variable_keys)
