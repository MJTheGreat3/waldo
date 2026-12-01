"""Copies the photo bucket to and from a tar stream, for deploy/backup. Runs inside the worker
pod, which already has boto3 and the S3 settings, and talks to SeaweedFS the way the api does.

    python -c "$(cat s3_tool.py)" backup  > photos.tar      every object, as a tar on stdout
    python -c "$(cat s3_tool.py)" restore < photos.tar      every entry, put back as an object
    python -c "$(cat s3_tool.py)" wipe                      delete every object
    python -c "$(cat s3_tool.py)" count                     "<objects> <bytes>"

Counts and messages go to stderr (count to stdout), so stdout stays clean for the tar.
"""

import io
import mimetypes
import os
import sys
import tarfile

import boto3
from botocore.config import Config

BUCKET = os.environ["S3_BUCKET"]
S3 = boto3.client(
    "s3",
    endpoint_url=os.environ["S3_ENDPOINT"],
    aws_access_key_id=os.environ["S3_ACCESS_KEY"],
    aws_secret_access_key=os.environ["S3_SECRET_KEY"],
    region_name="us-east-1",
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    ),
)


def keys():
    for page in S3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        for item in page.get("Contents", []):
            yield item["Key"], item["Size"]


def backup():
    n = 0
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        for key, _ in keys():
            data = S3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
            info = tarfile.TarInfo(key)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
            n += 1
    print(f"backed up {n} objects", file=sys.stderr)


def restore():
    n = 0
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
        for member in tar:
            if not member.isfile():
                continue
            body = tar.extractfile(member).read()
            kind = mimetypes.guess_type(member.name)[0] or "application/octet-stream"
            S3.put_object(Bucket=BUCKET, Key=member.name, Body=body, ContentType=kind)
            n += 1
    print(f"restored {n} objects", file=sys.stderr)


def wipe():
    n = 0
    for key, _ in list(keys()):
        S3.delete_object(Bucket=BUCKET, Key=key)
        n += 1
    print(f"deleted {n} objects", file=sys.stderr)


def count():
    items = list(keys())
    print(len(items), sum(size for _, size in items))


{"backup": backup, "restore": restore, "wipe": wipe, "count": count}[sys.argv[1]]()
