import tempfile
from unittest.mock import patch

from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APITestCase

from apps.story.models import Story


class EpubStreamCachingTests(APITestCase):
    """Reopening an EPUB should not re-download the whole file every time."""

    def setUp(self):
        # Production stores files on R2; keep the test on local disk.
        patcher = patch.object(
            Story._meta.get_field("epub_file"),
            "storage",
            FileSystemStorage(location=tempfile.mkdtemp()),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.story = Story.objects.create(
            title="Cached Book", slug="cached-epub-book", is_published=True
        )
        self.story.epub_file.save(
            "book.epub", SimpleUploadedFile("book.epub", b"PK-not-really-an-epub"), save=True
        )
        self.url = "/api/stories/cached-epub-book/epub-stream/"

    def test_response_carries_an_etag_and_cache_headers(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["ETag"])
        self.assertIn("max-age", response["Cache-Control"])

    def test_matching_etag_gets_a_304_without_the_body(self):
        etag = self.client.get(self.url)["ETag"]

        response = self.client.get(self.url, HTTP_IF_NONE_MATCH=etag)

        self.assertEqual(response.status_code, 304)
        self.assertEqual(response["ETag"], etag)
        self.assertEqual(response.content, b"")
