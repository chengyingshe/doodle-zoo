"""MinIO object access and public URLs."""
import os
from io import BytesIO

from minio import Minio


def minio_client() -> Minio:
    endpoint = os.environ["MINIO_ENDPOINT"].replace("http://", "").replace("https://", "")
    return Minio(endpoint, access_key=os.environ["MINIO_ACCESS_KEY"], secret_key=os.environ["MINIO_SECRET_KEY"], secure=os.environ["MINIO_ENDPOINT"].startswith("https://"))


def put_object(key: str, data: bytes, content_type: str = "image/png") -> None:
    minio_client().put_object(os.environ["MINIO_BUCKET"], key, BytesIO(data), len(data), content_type=content_type)


def get_object(key: str) -> bytes:
    response = minio_client().get_object(os.environ["MINIO_BUCKET"], key)
    try: return response.read()
    finally:
        response.close(); response.release_conn()


def public_url(key: str) -> str:
    return "/img/" + os.environ["MINIO_BUCKET"] + "/" + key
