"""Offline image derivative regression tests (no project services)."""
import asyncio
from io import BytesIO
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, features
from app.infra import thumbnails as t
from app.infra.imaging import webp_thumbnail


from conftest import BACKEND

def png(color=(240, 30, 60, 128), size=(1000, 500)):
    image = Image.new("RGBA", size, color)
    out = BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


class ThumbnailTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, MINIO_BUCKET="test")
        self.env.start()
        t._index = {}
        t._expires = 0

    def tearDown(self):
        self.env.stop()
        t._index = {}
        t._expires = 0

    def test_webp_dimensions_alpha_and_no_upscale(self):
        self.assertTrue(features.check("webp"))
        for edge, quality in ((160, 80), (256, 80), (640, 85)):
            image = Image.open(BytesIO(webp_thumbnail(png(), edge, quality)))
            self.assertEqual(image.size, (edge, edge // 2))
            self.assertEqual(image.getchannel("A").getextrema(), (128, 128))
        image = Image.open(BytesIO(webp_thumbnail(png(size=(40, 20)), 160, 80)))
        self.assertEqual(image.size, (40, 20))

    def test_hash_immutable_metadata_and_idempotence(self):
        client = Mock()
        client.list_objects.return_value = []
        first = t.generate_thumbnails("frames/7-walk1.png", png(), client=client)
        self.assertEqual(first["created"], 2)
        objects = {}
        for call in client.put_object.call_args_list:
            bucket, key, stream, length = call.args
            data = stream.getvalue()
            self.assertEqual(key, t.derivative_key("frames/7-walk1.png", int(key.rsplit("/", 1)[1].split("-")[0]), data))
            self.assertEqual(call.kwargs["metadata"]["Cache-Control"], t.CACHE_CONTROL)
            self.assertEqual(call.kwargs["content_type"], "image/webp")
            objects[key] = length
        client.put_object.reset_mock()
        second = t.generate_thumbnails("frames/7-walk1.png", png(), client=client, existing=objects)
        self.assertEqual(second["skipped"], 2)
        self.assertEqual(first["bytes"], second["bytes"])
        client.put_object.assert_not_called()
        changed = t.generate_thumbnails("frames/7-walk1.png", png((0, 240, 0, 255)), client=client, existing=objects)
        self.assertEqual(changed["created"], 2)

    def test_response_fallback_and_cached_inventory(self):
        row = dict(image_url="/img/test/drawings/a.png", frames={"walk1": "/img/test/frames/7-walk1.png"})
        fields = t.image_fields(row)
        self.assertEqual(fields["mediumUrl"], row["image_url"])
        self.assertEqual(fields["thumbUrl"], row["frames"]["walk1"])
        self.assertEqual(fields["frameThumbs"], row["frames"])
        key = t.derivative_key("frames/7-walk1.png", 160, b"content")
        client = Mock()
        client.list_objects.return_value = [SimpleNamespace(object_name=key, last_modified=None)]
        with patch.object(t, "minio_client", return_value=client):
            for _ in range(100):
                asyncio.run(t.refresh_thumbnails())
                self.assertEqual(t.image_fields(row)["thumbUrl"], "/img/test/" + key)
        client.list_objects.assert_called_once()
        self.assertEqual(t.image_fields(dict(image_url=row["image_url"]))["thumbUrl"], row["image_url"])

    def test_failure_falls_back_and_generation_is_nonfatal(self):
        with patch.object(t, "minio_client", side_effect=OSError), patch.object(t.log, "exception"):
            t.refresh_index()
            t.generate_thumbnails_safe("drawings/a.png", b"bad")
        self.assertEqual(t._index, {})

    def test_backfill_only_referenced_drawings_and_frames(self):
        import importlib.util
        from pathlib import Path
        path = BACKEND.parent / "scripts" / "backfill-thumbs.py"
        spec = importlib.util.spec_from_file_location("backfill_thumbs", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        keys = module.referenced_keys(dict(image_key="drawings/a.png",
            image_url="/img/test/drawings/a.png", frames='{"walk1":"/img/test/frames/7-walk1.png","sleep":"https://external.invalid/photo.png"}'))
        self.assertEqual(keys, {"drawings/a.png", "frames/7-walk1.png"})

    def test_api_serializers_include_derivatives(self):
        from app.domain.legacy import _camel_animal
        from app.api.animals import public_animal
        row = dict(id=7, image_url="/img/test/drawings/a.png", frames={"walk1": "/img/test/frames/7.png"})
        t._index[("drawings/a.png", 640)] = "thumbs/drawings/a.png/640-hash.webp"
        for serializer in (_camel_animal, public_animal):
            result = serializer(row)
            self.assertEqual(result["mediumUrl"], "/img/test/thumbs/drawings/a.png/640-hash.webp")
            self.assertEqual(result["thumbUrl"], row["frames"]["walk1"])
            self.assertEqual(result["frameThumbs"], row["frames"])

    def test_cleanup_all_hash_versions_with_exact_prefix(self):
        client = Mock()
        keys = ["thumbs/frames/7-walk1.png/256-old.webp", "thumbs/frames/7-walk1.png/256-new.webp"]
        client.list_objects.return_value = [SimpleNamespace(object_name=k) for k in keys]
        t._index[("frames/7-walk1.png", 256)] = keys[-1]
        t.remove_derivatives(client, "test", "frames/7-walk1.png")
        client.list_objects.assert_called_once_with("test", prefix="thumbs/frames/7-walk1.png/", recursive=True)
        self.assertEqual([c.args[1] for c in client.remove_object.call_args_list], keys)
        self.assertFalse(t._index)


if __name__ == "__main__":
    unittest.main()
