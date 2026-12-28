"""Connection settings for each emulator, so the rest of the project never handles endpoints or keys."""
import configparser
from pathlib import Path

import boto3
from botocore.config import Config

EMULATORS = ("floci", "aws-emulator")
AWS_EMULATOR_PORT = 9297


def _aws_emulator_settings(port: int = AWS_EMULATOR_PORT) -> dict:
    # The AWS Emulator writes a new certificate and access key on every start.
    folder = Path.home() / ".aws" / "emulator" / str(port)
    creds = configparser.ConfigParser()
    if not creds.read(folder / "emulator_credentials"):
        raise RuntimeError(f"AWS Emulator credentials not found in {folder}. Is the container running?")
    section = creds["default"] if "default" in creds else creds[creds.sections()[0]]
    return {
        "endpoint_url": f"https://127.0.0.1:{port}",
        "verify": str(folder / "ca.pem"),
        "aws_access_key_id": section["aws_access_key_id"],
        "aws_secret_access_key": section["aws_secret_access_key"],
    }


def make_client(service: str, emulator: str, fast_fail: bool = False):
    """Return a boto3 client for `service` on the chosen emulator.

    fast_fail disables retries and shortens timeouts so errors surface immediately.
    """
    if emulator == "floci":
        kwargs = {"endpoint_url": "http://localhost:4566", "aws_access_key_id": "test", "aws_secret_access_key": "test"}
        inject_host_prefix = True
    elif emulator == "aws-emulator":
        kwargs = _aws_emulator_settings()
        inject_host_prefix = False  # the AWS Emulator cannot resolve SDK-added host prefixes
    else:
        raise ValueError(f"emulator must be one of {EMULATORS}, got {emulator!r}")

    options = {"retries": {"max_attempts": 1}, "connect_timeout": 5, "read_timeout": 60} if fast_fail else {}
    config = Config(s3={"addressing_style": "path"}, inject_host_prefix=inject_host_prefix, **options)
    return boto3.client(service, region_name="us-east-1", config=config, **kwargs)
